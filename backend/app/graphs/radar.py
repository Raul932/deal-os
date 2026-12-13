"""Market Radar: rivals' paid creator posts in the evidence ledger become campaigns, and every
competitor of a campaign brand becomes a ranked opportunity. The step functions stay plain;
`build_radar_graph` wires them into LangGraph as steps."""

import asyncio
import hashlib
import itertools
import json
import logging
import math
import re
import sqlite3
import statistics
import threading
from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from typing import Any, Self, TypedDict, cast

from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)
from pydantic import model_validator

from app.config import (
    SCORE_PART_KEYS,
    PricingConfig,
    ScorePartKey,
    load_category_audience,
    load_pricing,
)
from app.graphs import inbound
from app.graphs.events import StepFailed, Update, step, stream_events
from app.models.db import connect
from app.models.schemas import (
    AgeBand,
    Audience,
    BriefRunRequest,
    BudgetTier,
    CampaignCreator,
    CampaignSummary,
    Exposure,
    Finding,
    ParsedBrief,
    RunEvent,
    ScanCounts,
    ScorePart,
)
from app.services.audience import combined_target, creator_audience
from app.services.brand_contacts import best_contact
from app.services.cache import CacheMissError, JsonValue, cached, demo_mode
from app.services.catalog_suggestions import import_suggestions_file, suggest_for_brands
from app.services.creator_pricing import BrandPricing, org_pricing, price_creator
from app.services.creators import NO_TERMS, CreatorTerms, creator_terms, local_day
from app.services.llm import LlmValidationError, ModelClient, call_llm, load_prompt
from app.services.offers import find_radar_offer
from app.services.orgs import catalog_by_id, find_sponsor, fold, match_sponsor
from app.services.pricing import (
    build_budget,
    estimated_post_views,
    offer_total,
    spend_floor,
)
from app.services.radar import (
    CampaignDraft,
    OpportunityDraft,
    campaign_creators,
    campaign_evidence,
    get_campaign_row,
    get_opportunity,
    save_scan,
)


@dataclass(frozen=True)
class PaidPost:
    """One post with a paid placement for one brand. Several ledger rows for the same post and
    brand (different detectors) are one post."""

    content_item_id: int
    exposure_ids: tuple[int, ...]
    creator_id: int
    brand: str
    category: str
    day: date
    views: int | None  # None: unknown, never 0 (#114)
    is_roster: bool = False  # the creator is ours; a roster-only cluster is never a campaign
    views_estimated: bool = False  # Instagram views from followers × reach rate (#114)


@dataclass(frozen=True)
class Cluster:
    brand: str
    posts: tuple[PaidPost, ...]  # sorted by (day, content_item_id)

    @property
    def creator_ids(self) -> frozenset[int]:
        return frozenset(p.creator_id for p in self.posts)

    @property
    def first_day(self) -> date:
        return self.posts[0].day

    @property
    def last_day(self) -> date:
        return self.posts[-1].day


def _post_views(row: sqlite3.Row, cfg: PricingConfig | None) -> tuple[int | None, bool]:
    """The post's views, and whether they are an estimate: an Instagram item without views
    gets followers × reach rate when the creator's follower count is known (#114). Without
    either the views are unknown (`None`), never 0."""
    if row["views"]:
        return row["views"], False
    followers = row["instagram_followers"]
    if row["platform"] == "instagram" and followers:
        return estimated_post_views(followers, bool(row["is_story"]), cfg), True
    return (0 if row["views"] == 0 else None), False


def load_paid_posts(
    conn: sqlite3.Connection, org_id: int, cfg: PricingConfig | None = None
) -> list[PaidPost]:
    """Every `paid_ad` post of the org's creators (roster and watchlist), one per post and
    brand. Ledger rows without a content item are left out: a campaign is made of posts. A
    ledger brand the catalog knows (an account handle that is a name variant, #162) is named
    by its catalog brand."""
    rows = conn.execute(
        "SELECT b.id, b.content_item_id, b.creator_id, b.brand, b.category, b.posted_at,"
        " ci.views, ci.platform, ci.is_story, c.is_roster, c.instagram_followers"
        " FROM brand_exposures b"
        " JOIN creators c ON c.id = b.creator_id"
        " JOIN content_items ci ON ci.id = b.content_item_id"
        " WHERE c.org_id = ? AND b.exposure_type = 'paid_ad'"
        " ORDER BY b.id",
        (org_id,),
    ).fetchall()
    sponsors = catalog_by_id(conn, org_id)
    names: dict[str, str] = {}
    grouped: dict[tuple[int, str], list[sqlite3.Row]] = {}
    for row in rows:
        raw: str = row["brand"]
        if raw not in names:
            sponsor = match_sponsor(sponsors, raw)
            names[raw] = sponsor.brand if sponsor else raw
        grouped.setdefault((row["content_item_id"], names[raw]), []).append(row)
    posts: list[PaidPost] = []
    for (item, brand), group in grouped.items():
        first = group[0]
        views, estimated = _post_views(first, cfg)
        posts.append(
            PaidPost(
                content_item_id=item,
                exposure_ids=tuple(r["id"] for r in group),
                creator_id=first["creator_id"],
                brand=brand,
                category=first["category"],
                day=local_day(first["posted_at"]),
                views=views,
                is_roster=bool(first["is_roster"]),
                views_estimated=estimated,
            )
        )
    return posts


def cluster_campaigns(posts: Sequence[PaidPost], today: date, cfg: PricingConfig) -> list[Cluster]:
    """Posts inside the campaign window, grouped by brand and split wherever two consecutive
    posts are more than `campaign_gap_days` apart. Only clusters with at least
    `campaign_min_creators` distinct creators, at least one of them outside the roster, are
    campaigns: a roster-only cluster is our own deal, not market information (#114)."""
    by_brand: dict[str, list[PaidPost]] = {}
    for p in posts:
        if p.day <= today and (today - p.day).days <= cfg.campaign_window_days:
            by_brand.setdefault(p.brand, []).append(p)
    clusters: list[Cluster] = []
    for brand, brand_posts in by_brand.items():
        brand_posts.sort(key=lambda p: (p.day, p.content_item_id))
        run: list[PaidPost] = [brand_posts[0]]
        for p in brand_posts[1:]:
            if (p.day - run[-1].day).days > cfg.campaign_gap_days:
                clusters.append(Cluster(brand, tuple(run)))
                run = []
            run.append(p)
        clusters.append(Cluster(brand, tuple(run)))
    campaigns = [
        c
        for c in clusters
        if len(c.creator_ids) >= cfg.campaign_min_creators and any(not p.is_roster for p in c.posts)
    ]
    return sorted(campaigns, key=lambda c: (c.brand, c.first_day))


def creator_spend(
    median_views_10: int | None,
    default_cpm_eur: float | None,
    post_views: Sequence[int],
    cfg: PricingConfig,
    terms: CreatorTerms = NO_TERMS,
    category: str | None = None,
    is_partner: bool = False,
) -> float | None:
    """The creator's price for this brand, the same as in an offer (`price_creator`: their
    base × the category multiplier × the partner factor). The views are the creator's median
    views; with no `median_views_10`, the median views of their campaign posts. `None` when the
    price depends on views and there are none (no fixed base fee, no median, no known post
    views): an unknown price, never 0."""
    if median_views_10 is not None:
        views = median_views_10
    elif post_views:
        views = int(statistics.median(post_views))
    elif terms.base_fee_eur is not None:
        views = 0  # a fixed base fee does not depend on views
    else:
        return None
    brand = BrandPricing(category, is_partner)
    return price_creator(views, default_cpm_eur, terms, brand, cfg).price_eur


def describe_campaign(
    conn: sqlite3.Connection, org_id: int, cluster: Cluster, cfg: PricingConfig
) -> CampaignDraft:
    """A cluster's facts: creators with their views, first and last day, total views and the
    estimated spend (each creator's price, counted once per creator, summed; with no known
    price, the floor of the brand's budget tier, marked `spend_is_floor`; #158)."""
    views_by_creator: dict[int, list[int]] = {}  # known views only
    for p in cluster.posts:
        known = views_by_creator.setdefault(p.creator_id, [])
        if p.views is not None:
            known.append(p.views)
    ids = sorted(views_by_creator)
    marks = ",".join("?" * len(ids))
    rows: dict[int, sqlite3.Row] = {
        r["id"]: r
        for r in conn.execute(
            "SELECT id, name, avatar_url, is_roster, median_views_10, default_cpm_eur,"
            " is_premium, base_fee_eur, refused_categories_json, category_factors_json"
            f" FROM creators WHERE org_id = ? AND id IN ({marks})",
            (org_id, *ids),
        )
    }
    creators = sorted(
        (
            CampaignCreator(
                creator_id=cid,
                name=rows[cid]["name"],
                avatar_url=rows[cid]["avatar_url"],
                is_roster=bool(rows[cid]["is_roster"]),
                views=sum(views_by_creator[cid]) if views_by_creator[cid] else None,
            )
            for cid in ids
        ),
        key=lambda c: (-(c.views or 0), c.name),
    )
    sponsor = find_sponsor(conn, org_id, cluster.brand)
    if sponsor is not None:
        category = sponsor.category
    else:
        counts = Counter(p.category for p in cluster.posts)
        category = min(counts, key=lambda c: (-counts[c], c))
    prices = [
        creator_spend(
            rows[cid]["median_views_10"],
            rows[cid]["default_cpm_eur"],
            views_by_creator[cid],
            cfg,
            creator_terms(rows[cid]),
            category,
            bool(sponsor and sponsor.is_ecosystem_partner),
        )
        for cid in ids
    ]
    known_prices = [x for x in prices if x is not None]
    # No creator price known: the floor of the brand's budget tier, shown as a floor (#158)
    tier: BudgetTier = sponsor.budget_tier if sponsor else "mid"
    spend = offer_total(known_prices) if known_prices else spend_floor(tier, cfg)
    return CampaignDraft(
        brand=cluster.brand,
        category=category,
        creators=creators,
        first_seen=cluster.first_day,
        last_seen=cluster.last_day,
        total_views=(
            sum(v for p in cluster.posts if (v := p.views) is not None)
            if any(p.views is not None for p in cluster.posts)
            else None
        ),
        est_spend_eur=spend,
        exposure_ids=sorted(i for p in cluster.posts for i in p.exposure_ids),
        views_estimated=any(p.views_estimated for p in cluster.posts),
        post_count=len(cluster.posts),
        spend_is_floor=not known_prices,
    )


CAPTION_LIMIT = 600


def summary_source(conn: sqlite3.Connection, draft: CampaignDraft) -> str:
    """What the model reads about a campaign: one block per post, ordered by day, with the
    creator, platform, day, title, caption, hashtags and transcript summary. No views and no
    prices."""
    marks = ",".join("?" * len(draft.exposure_ids))
    rows = conn.execute(
        "SELECT ci.id, c.name, ci.platform, b.posted_at, ci.title, ci.caption,"
        " ci.hashtags_json, ci.transcript_summary FROM brand_exposures b"
        " JOIN content_items ci ON ci.id = b.content_item_id"
        " JOIN creators c ON c.id = b.creator_id"
        f" WHERE b.id IN ({marks}) ORDER BY b.id",
        draft.exposure_ids,
    ).fetchall()
    blocks: dict[int, tuple[date, str]] = {}
    for r in rows:
        if r["id"] in blocks:
            continue
        day = local_day(r["posted_at"])
        hashtags: list[str] = json.loads(r["hashtags_json"] or "[]")
        tags = " ".join("#" + str(t).lstrip("#") for t in hashtags)
        parts = [
            f"{r['name']} · {r['platform']} · {day}",
            r["title"] or "",
            (r["caption"] or "")[:CAPTION_LIMIT],
            tags,
            r["transcript_summary"] or "",
        ]
        blocks[r["id"]] = (day, "\n".join(p for p in parts if p))
    ordered = sorted(blocks.items(), key=lambda kv: (kv[1][0], kv[0]))
    return "\n\n".join(text for _, (_, text) in ordered)


NUMBER = re.compile(r"\d[\d.,]*\d|\d")
MAX_KEY_MESSAGES = 3


def _summary_schema(shown: str) -> type[CampaignSummary]:
    """`CampaignSummary` that rejects any number not written as such in the text the model is
    shown (the brand line and the posts; whole number tokens are compared, so "2" does not pass
    on the strength of "2026"), and more than three key messages, so such an answer goes through
    `call_llm`'s retry."""

    allowed = set(NUMBER.findall(shown))

    class SourcedSummary(CampaignSummary):
        @model_validator(mode="after")
        def _numbers_from_posts(self) -> Self:
            if len(self.key_messages) > MAX_KEY_MESSAGES:
                raise ValueError(f"key_messages holds at most {MAX_KEY_MESSAGES} items")
            for text in (self.angle, *self.key_messages):
                for number in NUMBER.findall(text):
                    if number not in allowed:
                        raise ValueError(f"{number!r} is not written in the posts: drop it")
            return self

    return SourcedSummary


class _NoFallback(Exception):
    """The fallback cache holds nothing for this request."""


def summarize_campaign(source: str, brand: str, client: ModelClient) -> CampaignSummary:
    """The campaign's angle and key messages from the model. An answer that fails validation
    twice leaves both empty, and that empty summary is cached (`llm_fallback`) so a later scan
    replays it, also under DEMO_MODE, instead of asking again. Other LLM errors propagate.

    The cache is shared by every worktree (#219), so the fallback is keyed by the prompt text
    and the schema too, as `call_llm` does: a broken prompt in one worktree cannot leave an
    empty summary for the others. Under DEMO_MODE only, the key from before (model, prompt
    name, user text) is also read, so a fallback cached earlier still replays."""
    shown = f"Brand: {brand}\n\n{source}"
    schema = _summary_schema(shown)
    request: dict[str, JsonValue] = {
        "model": client.model_id,
        "prompt": "campaign_summary",
        "prompt_sha256": hashlib.sha256(load_prompt("campaign_summary").encode()).hexdigest(),
        "schema": cast(dict[str, JsonValue], schema.model_json_schema()),
        "user": shown,
    }
    legacy: dict[str, JsonValue] = {
        "model": client.model_id,
        "prompt": "campaign_summary",
        "user": shown,
    }

    def no_fallback() -> JsonValue:
        raise _NoFallback

    for key in (request, legacy) if demo_mode() else (request,):
        try:
            cached("llm_fallback", key, no_fallback)
            return CampaignSummary(angle="", key_messages=[])
        except (_NoFallback, CacheMissError):
            pass
    try:
        answer = call_llm("campaign_summary", shown, schema, client=client)
    except LlmValidationError:
        empty: JsonValue = {"angle": "", "key_messages": []}
        cached("llm_fallback", request, lambda: empty)
        return CampaignSummary(angle="", key_messages=[])
    return CampaignSummary(angle=answer.angle, key_messages=answer.key_messages)


SCORE_PART_LABEL: dict[ScorePartKey, str] = {
    "recency": "Recency",
    "paid_posts": "Paid posts",
    "creators": "Creators",
    "views": "Views",
    "budget_tier": "Budget tier",
    "contact": "Contact found",
}


def _part_values(
    post_count: int,
    creator_count: int,
    total_views: int | None,
    days_since_last_post: int,
    budget_tier: BudgetTier,
    has_contact: bool,
    cfg: PricingConfig,
) -> dict[ScorePartKey, float]:
    s = cfg.opportunity_score
    views = (
        min(math.log10(1 + total_views) / math.log10(1 + s.views_reference), 1.0)
        if total_views
        else 0.0
    )
    return {
        "recency": math.exp(-max(days_since_last_post, 0) / cfg.opportunity_decay_days),
        "paid_posts": min(post_count / s.paid_posts_cap, 1.0),
        "creators": min(creator_count / s.creators_cap, 1.0),
        "views": views,
        "budget_tier": cfg.budget_tier_weight[budget_tier],
        "contact": 1.0 if has_contact else 0.0,
    }


def score_parts(
    *,
    post_count: int,
    creator_count: int,
    total_views: int | None,
    views_estimated: bool,
    days_since_last_post: int,
    budget_tier: BudgetTier,
    has_contact: bool,
    cfg: PricingConfig,
) -> list[ScorePart]:
    """The six parts of an opportunity's score (#158), in `SCORE_PART_KEYS` order. Each value is
    0..1 and its points are weight × value; unknown views give the views part 0, never a zero
    score."""
    values = _part_values(
        post_count,
        creator_count,
        total_views,
        days_since_last_post,
        budget_tier,
        has_contact,
        cfg,
    )
    weights = cfg.opportunity_score.weights
    return [
        ScorePart(
            key=key,
            label=SCORE_PART_LABEL[key],
            value=round(values[key], 4),
            points=round(weights[key] * values[key], 4),
            estimated=key == "views" and views_estimated and bool(total_views),
            unknown=key == "views" and not total_views,
        )
        for key in SCORE_PART_KEYS
    ]


def opportunity_score(parts: Sequence[ScorePart], cfg: PricingConfig) -> float:
    """Σ weight × part value, to 4 decimals (#158). Weights come from `pricing.yaml`."""
    weights = cfg.opportunity_score.weights
    return round(sum(weights[p.key] * p.value for p in parts), 4)


def _days(draft: CampaignDraft) -> str:
    if draft.first_seen == draft.last_seen:
        return f"on {draft.first_seen}"
    return f"from {draft.first_seen} to {draft.last_seen}"


def _why_now(draft: CampaignDraft, brand: str, active: bool, cfg: PricingConfig) -> str:
    seen = (
        f"{draft.brand} ran paid posts with {len(draft.creators)}"
        f" creator{'' if len(draft.creators) == 1 else 's'}"
        f" {_days(draft)}; "
    )
    if active:
        return seen + f"{brand} is also running paid posts"
    return seen + f"{brand} has no paid post in the last {cfg.opportunity_active_days} days"


def _same_brand_why_now(draft: CampaignDraft) -> str:
    names = ", ".join(c.name for c in draft.creators)
    return f"{draft.brand} paid {names} for paid posts {_days(draft)}; offer them our roster next."


def recent_paid_brands(
    conn: sqlite3.Connection, org_id: int, today: date, cfg: PricingConfig
) -> set[str]:
    """Folded brands with a `paid_ad` ledger row of the org's creators within
    `opportunity_active_days`, including rows without a content item (which `load_paid_posts`
    leaves out)."""
    rows = conn.execute(
        "SELECT b.brand, b.posted_at FROM brand_exposures b"
        " JOIN creators c ON c.id = b.creator_id"
        " WHERE c.org_id = ? AND b.exposure_type = 'paid_ad'",
        (org_id,),
    ).fetchall()
    return {
        fold(r["brand"])
        for r in rows
        if r["posted_at"]
        and 0 <= (today - local_day(r["posted_at"])).days <= cfg.opportunity_active_days
    }


def score_opportunities(
    conn: sqlite3.Connection,
    org_id: int,
    drafts: Sequence[CampaignDraft],
    paid: Sequence[PaidPost],
    today: date,
    cfg: PricingConfig,
) -> list[OpportunityDraft]:
    """Per campaign: one `same_brand` opportunity for the campaign brand itself (also outside
    the catalog, tier `mid`; #114), then one per catalog competitor, best score first. A
    campaign brand outside the catalog gives no competitors. A competitor outside the catalog
    gets the campaign's category and tier `mid`. Active: a paid post of the competitor within
    `opportunity_active_days`."""
    recent = {
        fold(p.brand) for p in paid if 0 <= (today - p.day).days <= cfg.opportunity_active_days
    } | recent_paid_brands(conn, org_id, today, cfg)
    found: list[OpportunityDraft] = []

    def parts_for(draft: CampaignDraft, brand: str, tier: BudgetTier) -> list[ScorePart]:
        return score_parts(
            post_count=draft.post_count,
            creator_count=len(draft.creators),
            total_views=draft.total_views,
            views_estimated=draft.views_estimated,
            days_since_last_post=(today - draft.last_seen).days,
            budget_tier=tier,
            has_contact=best_contact(conn, org_id, brand) is not None,
            cfg=cfg,
        )

    for index, draft in enumerate(drafts):
        sponsor = find_sponsor(conn, org_id, draft.brand)
        own_tier: BudgetTier = sponsor.budget_tier if sponsor else "mid"
        own_parts = parts_for(draft, draft.brand, own_tier)
        found.append(
            OpportunityDraft(
                campaign_index=index,
                brand=draft.brand,
                category=draft.category,
                is_active=True,
                budget_tier=own_tier,
                score=opportunity_score(own_parts, cfg),
                score_parts=own_parts,
                why_now=_same_brand_why_now(draft),
                est_budget_eur=draft.est_spend_eur,
                campaign_brand_is_partner=False,
                kind="same_brand",
            )
        )
        if sponsor is None:
            continue
        seen = {fold(sponsor.brand)}
        for name in sponsor.competitors:
            if fold(name) in seen:
                continue
            rival = find_sponsor(conn, org_id, name)
            brand = rival.brand if rival else name.strip()
            seen.add(fold(name))
            if fold(brand) in seen and fold(brand) != fold(name):
                continue
            seen.add(fold(brand))
            category = rival.category if rival else draft.category
            tier: BudgetTier = rival.budget_tier if rival else "mid"
            names = (rival.brand, *rival.name_variants) if rival else (brand,)
            active = any(fold(n) in recent for n in names)
            rival_parts = parts_for(draft, brand, tier)
            found.append(
                OpportunityDraft(
                    campaign_index=index,
                    brand=brand,
                    category=category,
                    is_active=active,
                    budget_tier=tier,
                    score=opportunity_score(rival_parts, cfg),
                    score_parts=rival_parts,
                    why_now=_why_now(draft, brand, active, cfg),
                    est_budget_eur=draft.est_spend_eur,
                    campaign_brand_is_partner=sponsor.is_ecosystem_partner,
                )
            )
    return sorted(found, key=lambda o: (-o.score, o.campaign_index, o.brand))


log = logging.getLogger(__name__)


STEPS = (
    "cluster_campaigns",
    "summarize_campaigns",
    "score_opportunities",
    "save_scan",
    "suggest_sponsors",
)


class RadarState(TypedDict):
    """The scan's state. It starts with `org_id`, `today`, `llm` and `cfg`; each step adds
    its own."""

    org_id: int
    today: date
    llm: ModelClient
    cfg: PricingConfig
    paid: list[PaidPost]
    clusters: list[Cluster]
    drafts: list[CampaignDraft]
    opportunities: list[OpportunityDraft]
    counts: ScanCounts
    save: bool
    # read from the Chrome file, rows of it skipped, made by the model, failed, left for later
    suggested: tuple[int, int, int, int, int]


def _in_window(paid: Sequence[PaidPost], today: date, cfg: PricingConfig) -> list[PaidPost]:
    return [p for p in paid if p.day <= today and (today - p.day).days <= cfg.campaign_window_days]


def _cluster_node(state: RadarState) -> Update:
    with closing(connect()) as conn:
        paid = load_paid_posts(conn, state["org_id"], state["cfg"])
    return {"paid": paid, "clusters": cluster_campaigns(paid, state["today"], state["cfg"])}


def _cluster_detail(state: RadarState, update: Update) -> str:
    in_window = _in_window(update["paid"], state["today"], state["cfg"])
    return f"{len(update['clusters'])} campaigns from {len(in_window)} paid posts"


def _summarize_node(state: RadarState) -> Update:
    drafts: list[CampaignDraft] = []
    with closing(connect()) as conn:
        for cluster in state["clusters"]:
            draft = describe_campaign(conn, state["org_id"], cluster, state["cfg"])
            summary = summarize_campaign(summary_source(conn, draft), draft.brand, state["llm"])
            draft.angle_summary = summary.angle
            draft.key_messages = summary.key_messages
            drafts.append(draft)
    return {"drafts": drafts}


def _summarize_detail(state: RadarState, update: Update) -> str:
    return f"{len(update['drafts'])} campaigns priced and summarized"


def _score_node(state: RadarState) -> Update:
    with closing(connect()) as conn:
        found = score_opportunities(
            conn, state["org_id"], state["drafts"], state["paid"], state["today"], state["cfg"]
        )
    return {"opportunities": found}


def _score_detail(state: RadarState, update: Update) -> str:
    found: list[OpportunityDraft] = update["opportunities"]
    if not found:
        return "0 opportunities"
    return f"{len(found)} opportunities, top {found[0].brand} {found[0].score}"


def _save_node(state: RadarState) -> Update:
    if state["save"]:
        with closing(connect()) as conn:
            save_scan(conn, state["org_id"], state["drafts"], state["opportunities"])
    counts = ScanCounts(
        exposures_scanned=sum(
            len(p.exposure_ids) for p in _in_window(state["paid"], state["today"], state["cfg"])
        ),
        campaigns=len(state["drafts"]),
        opportunities=len(state["opportunities"]),
    )
    return {"counts": counts}


def _save_detail(state: RadarState, update: Update) -> str:
    counts: ScanCounts = update["counts"]
    verb = "saved" if state["save"] else "found (dry run, not saved)"
    return f"{verb} {counts.campaigns} campaigns and {counts.opportunities} opportunities"


def _suggest_node(state: RadarState) -> Update:
    """Catalog suggestions (#162), only when the scan saves: the Chrome research file, then the
    model for each campaign brand that is outside the catalog and that no suggestion covers. A
    model error skips the brand and never fails the scan."""
    if not state["save"]:
        return {"suggested": (0, 0, 0, 0, 0)}
    with closing(connect()) as conn:
        warnings: list[str] = []
        imported = import_suggestions_file(conn, state["org_id"], warnings)
        for warning in warnings:
            log.warning("catalog suggestions file (org %s): %s", state["org_id"], warning)
        run = suggest_for_brands(
            conn,
            state["org_id"],
            [d.brand for d in state["drafts"]],
            state["llm"],
            state["today"],
        )
    return {"suggested": (imported, len(warnings), run.made, run.failed, run.capped)}


def _suggest_detail(state: RadarState, update: Update) -> str:
    if not state["save"]:
        return "skipped (dry run)"
    imported, skipped, made, failed, capped = update["suggested"]
    text = f"{imported} catalog suggestions read, {made} new from the model"
    for count, label in ((skipped, "rows skipped"), (failed, "failed"), (capped, "left for later")):
        text += f", {count} {label}" if count else ""
    return text


def build_radar_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """cluster_campaigns → summarize_campaigns → score_opportunities → save_scan →
    suggest_sponsors."""
    graph = StateGraph(RadarState)
    nodes = [
        step("cluster_campaigns", _cluster_node, _cluster_detail),
        step("summarize_campaigns", _summarize_node, _summarize_detail),
        step("score_opportunities", _score_node, _score_detail),
        step("save_scan", _save_node, _save_detail),
        step("suggest_sponsors", _suggest_node, _suggest_detail),
    ]
    for name, node in zip(STEPS, nodes, strict=True):
        graph.add_node(name, node)  # pyright: ignore[reportUnknownMemberType]
    graph.add_edge(START, STEPS[0])
    for before, after in itertools.pairwise(STEPS):
        graph.add_edge(before, after)
    graph.add_edge(STEPS[-1], END)
    return graph.compile()  # pyright: ignore[reportUnknownMemberType]


def scan_state(
    org_id: int,
    today: date,
    llm: ModelClient,
    cfg: PricingConfig | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Runs the scan graph and returns its final state, priced with `cfg` or else the
    organization's pricing rules. With `save=False` the org's stored
    radar feed is left untouched. A failing step re-raises its cause, so an `LlmError` reaches
    the caller as itself."""
    if cfg is None:
        with closing(connect()) as conn:
            cfg = org_pricing(conn, org_id)
    state: dict[str, Any] = {
        "org_id": org_id,
        "today": today,
        "llm": llm,
        "cfg": cfg,
        "save": save,
    }
    try:
        return build_radar_graph().invoke(state)  # pyright: ignore[reportUnknownMemberType]
    except StepFailed as failed:
        if failed.__cause__ is not None:
            raise failed.__cause__ from None
        raise


def run_scan(
    org_id: int, today: date, llm: ModelClient, cfg: PricingConfig | None = None
) -> ScanCounts:
    """Re-clusters the org's ledger and replaces its radar feed."""
    return scan_state(org_id, today, llm, cfg)["counts"]


# --- Counter-campaign: a radar opportunity as a brief for the competitor (#34) -----------


@dataclass(frozen=True)
class CounterBrief:
    """What the counter-campaign run starts from."""

    request: BriefRunRequest  # the synthetic brief and the competitor chips
    campaign_id: int
    rival: str  # the campaign brand
    est_spend_eur: float | None  # None: the campaign's spend is unknown
    blocked: dict[int, Finding]  # creator id → forced hard_block finding
    same_brand: bool = False  # a pitch to the campaign brand itself (#114)
    spend_is_floor: bool = False  # est_spend_eur is the budget-tier floor, not a measured spend
    budget_tier: BudgetTier = "mid"  # the pitched brand's tier: its floor sizes the budget
    budget_is_floor: bool = False  # the tier floor, not the spend, set the budget (#159)
    target_source: str = ""  # where the target came from, for the step detail (#159)
    # Lines for matching only (tone fit, affinity, brand fit): never shown or shared (#159)
    match_context: tuple[str, ...] = ()


def _counter_chips(conn: sqlite3.Connection, org_id: int, brand: str, rival: str) -> list[str]:
    """The competitor's catalog competitors, then the rival unless one of them already names it
    (any spelling of its catalog entry); de-duplicated by `fold`, in that order."""
    rival_sponsor = find_sponsor(conn, org_id, rival)
    rival_names = {fold(rival)}
    if rival_sponsor is not None:
        rival_names |= {fold(n) for n in (rival_sponsor.brand, *rival_sponsor.name_variants)}
    sponsor = find_sponsor(conn, org_id, brand)
    chips: list[str] = []
    seen: set[str] = set()
    for name in sponsor.competitors if sponsor else ():
        key = fold(name)
        if key and key not in seen:
            seen.add(key)
            chips.append(name.strip())
    if not seen & rival_names:
        chips.append(rival.strip())
    return chips


def _words(category: str) -> str:
    return category.replace("_", " ")


@dataclass(frozen=True)
class _Target:
    bands: list[AgeBand]
    countries: list[str]
    source: str  # "2 creators' audience", "the beauty default" or both
    default: str | None = None  # the default's name ("beauty") when any part comes from one


def _counter_target(
    conn: sqlite3.Connection,
    org_id: int,
    creators: Sequence[CampaignCreator],
    category: str | None,
) -> _Target:
    """The campaign creators' combined audience, each weighted by their views in the campaign
    (estimated views count, #158); creators without audience data are skipped. When that gives
    no age band, or no country, that part is the category's default, else the general one
    (#159)."""
    audiences: dict[int, Audience] = {}
    if creators:
        marks = ",".join("?" * len(creators))
        for r in conn.execute(
            "SELECT id, verified_audience_json, estimated_audience_json FROM creators"
            f" WHERE org_id = ? AND id IN ({marks})",
            (org_id, *(c.creator_id for c in creators)),
        ):
            if (audience := creator_audience(r)) is not None:
                audiences[r["id"]] = audience
    weighted = [
        (audience, c.views or 0)
        for c in creators
        if (audience := audiences.get(c.creator_id)) is not None
    ]
    bands, countries = combined_target(weighted)
    sources: list[str] = []
    default_name: str | None = None
    if bands or countries:
        n = len(weighted)
        sources.append(f"{n} creator's audience" if n == 1 else f"{n} creators' audience")
    if not bands or not countries:
        default, name = load_category_audience().target(category)
        bands = bands or list(default.age_bands)
        countries = countries or list(default.countries)
        sources.append(f"the {_words(name)} default")
        default_name = _words(name)
    return _Target(bands, countries, " and ".join(sources), default_name)


def _brand_context(conn: sqlite3.Connection, org_id: int, brand: str, category: str) -> list[str]:
    """The brand's catalog entry as match text (#159): its category, then its adjacent
    categories. For matching only (`CounterBrief.match_context`): never part of the brief's
    shown or shared objectives. A new catalog brand with no adjacent categories still names
    its category."""
    lines = [f"{brand} is a {_words(category)} brand"] if category else []
    sponsor = find_sponsor(conn, org_id, brand)
    adjacent = [_words(c) for c in sponsor.adjacent_categories] if sponsor else []
    if adjacent:
        lines.append(f"{brand} also fits {', '.join(adjacent)}")
    return lines


def _floor_tier(conn: sqlite3.Connection, org_id: int, brand: str, tier: BudgetTier) -> BudgetTier:
    """The tier whose floor sizes a build with no measured spend: the pitched brand's own tier
    when it is in the catalog, else the low tier (the conservative reading; the floor values
    are Raul's open decision, #157 R1 and #186 S1)."""
    sponsor = find_sponsor(conn, org_id, brand)
    return sponsor.budget_tier if sponsor else "low"


def _budget(
    spend: float | None, tier: BudgetTier, cfg: PricingConfig | None, spend_is_floor: bool = False
) -> tuple[float, bool]:
    """The build budget (`build_budget`) and whether the tier floor set it. A stored spend that
    is itself a floor (the rival's tier, no creator price known) is no spend: the build's own
    tier floor applies."""
    cfg = cfg or load_pricing()
    measured = None if spend_is_floor else spend
    budget = build_budget(measured, tier, cfg)
    return budget, (measured or 0.0) < spend_floor(tier, cfg)


def build_counter_brief(
    conn: sqlite3.Connection,
    org_id: int,
    opportunity_id: int,
    media_base: str,
    cfg: PricingConfig | None = None,
) -> CounterBrief:
    """The synthetic brief for an opportunity's competitor: sized on the rival's estimated
    spend (never below the competitor's budget-tier floor), aimed at the rival creators'
    combined audience (else the category default), with every rival creator blocked by their
    newest post in the campaign. Raises `LookupError` for an opportunity that is not the org's
    or whose campaign is no longer current."""
    opportunity = get_opportunity(conn, org_id, opportunity_id)
    campaign = get_campaign_row(conn, org_id, opportunity.campaign_id) if opportunity else None
    if opportunity is None or campaign is None:
        raise LookupError(f"Opportunity {opportunity_id} not found")
    rival: str = campaign["brand"]
    known_spend: float | None = campaign["est_spend_eur"]
    creators = campaign_creators(campaign)
    angle = (campaign["angle_summary"] or "").strip()
    if opportunity.kind == "same_brand":
        return _same_brand_brief(conn, org_id, campaign, creators, opportunity.budget_tier, cfg)
    target = _counter_target(conn, org_id, creators, opportunity.category)
    spend_is_floor = bool(campaign["spend_is_floor"])
    tier = opportunity.budget_tier
    if spend_is_floor:
        tier = _floor_tier(conn, org_id, opportunity.brand, tier)
    budget, is_floor = _budget(known_spend, tier, cfg, spend_is_floor)
    objectives = [f"Reach the audience {rival} reached with {len(creators)} creators"]
    if angle:
        objectives.append(f"Differentiate from {rival}'s angle: {angle}")
    context = _brand_context(conn, org_id, opportunity.brand, opportunity.category)
    brief = ParsedBrief(
        brand=opportunity.brand,
        category=opportunity.category,
        budget_eur=budget,
        target_age_bands=target.bands,
        target_countries=target.countries,
        target_default=target.default,
        objectives=objectives,
        mandatory_messages=[],
        exclusions=[],
    )
    newest: dict[int, Exposure] = {}
    for exposure in campaign_evidence(
        conn, org_id, json.loads(campaign["exposure_ids_json"]), media_base
    ):
        newest[exposure.creator_id] = exposure  # oldest first, so the last one wins
    reason = (
        f"Ran {rival}'s paid campaign {campaign['first_seen']} – {campaign['last_seen']}:"
        " blocked for this counter-campaign"
    )
    blocked = {
        c.creator_id: Finding(
            severity="hard_block", reason=reason, exposure=newest.get(c.creator_id)
        )
        for c in creators
    }
    chips = _counter_chips(conn, org_id, opportunity.brand, rival)
    return CounterBrief(
        request=BriefRunRequest(brief=brief, competitors=chips),
        campaign_id=campaign["id"],
        rival=rival,
        est_spend_eur=known_spend,
        spend_is_floor=spend_is_floor,
        blocked=blocked,
        budget_tier=tier,
        budget_is_floor=is_floor,
        target_source=target.source,
        match_context=tuple(context),
    )


def _key_messages(campaign: sqlite3.Row) -> list[str]:
    raw: object = json.loads(campaign["key_messages_json"] or "[]")
    if not isinstance(raw, list):
        return []
    return [m.strip() for m in raw if isinstance(m, str) and m.strip()]  # pyright: ignore[reportUnknownVariableType]


def _same_brand_brief(
    conn: sqlite3.Connection,
    org_id: int,
    campaign: sqlite3.Row,
    creators: Sequence[CampaignCreator],
    tier: BudgetTier,
    cfg: PricingConfig | None,
) -> CounterBrief:
    """The brief for pitching the campaign brand itself (#114): its next wave with our roster,
    sized on its estimated spend (never below its budget-tier floor), aimed at its creators'
    audience (else the category default), matched on its angle and key messages. Its creators
    promoted this brand, which is affinity, not a conflict, so no one is blocked; the inbound
    audit still blocks roster creators who promoted its competitors."""
    brand: str = campaign["brand"]
    category: str = campaign["category"]
    known_spend: float | None = campaign["est_spend_eur"]
    target = _counter_target(conn, org_id, creators, category)
    spend_is_floor = bool(campaign["spend_is_floor"])
    if spend_is_floor:
        tier = _floor_tier(conn, org_id, brand, tier)
    budget, is_floor = _budget(known_spend, tier, cfg, spend_is_floor)
    objectives = [f"Continue {brand}'s creator campaign with new faces"]
    angle = (campaign["angle_summary"] or "").strip()
    if angle:
        objectives.append(f"Angle that worked: {angle}")
    context = _brand_context(conn, org_id, brand, category)
    messages = _key_messages(campaign)
    if messages:
        context.insert(0, f"Key messages: {'; '.join(messages)}")
    brief = ParsedBrief(
        brand=brand,
        category=category,
        budget_eur=budget,
        target_age_bands=target.bands,
        target_countries=target.countries,
        target_default=target.default,
        objectives=objectives,
        mandatory_messages=[],
        exclusions=[],
    )
    sponsor = find_sponsor(conn, org_id, brand)
    chips: list[str] = []
    for name in sponsor.competitors if sponsor else ():
        if fold(name) not in {fold(c) for c in chips}:
            chips.append(name)
    return CounterBrief(
        request=BriefRunRequest(brief=brief, competitors=chips),
        campaign_id=campaign["id"],
        rival=brand,
        est_spend_eur=known_spend,
        spend_is_floor=spend_is_floor,
        blocked={},
        same_brand=True,
        budget_tier=tier,
        budget_is_floor=is_floor,
        target_source=target.source,
        match_context=tuple(context),
    )


# The inbound steps after the brief, without `generate_concepts`: the counter-campaign's
# contract (contracts/mocks/events_radar_build.json) has no concepts step.
COUNTER_STEPS = (
    "build_synthetic_brief",
    *(s for s in inbound.STEPS[1:] if s != "generate_concepts"),
)


def _eur(amount: float) -> str:
    return f"€{amount:,.2f}"


def _spend(amount: float | None, is_floor: bool = False) -> str:
    """A spend for a detail line. A budget-tier floor is never worded as a measured spend."""
    if amount is None:
        return "unknown"
    if is_floor:
        return f"at least {_eur(amount)} (budget-tier floor estimate)"
    return f"est. {_eur(amount)}"


def _budget_note(counter: CounterBrief) -> str:
    """The budget's basis for a detail line, with the spend and the floor kept apart (#159): a
    spend that is itself a floor gives no measured spend; a spend below the tier floor is named
    as below it."""
    who = "campaign" if counter.same_brand else "rival"
    tier = counter.budget_tier
    if counter.spend_is_floor or counter.est_spend_eur is None:
        return f"no measured spend; budget is the {tier}-tier floor"
    if counter.budget_is_floor:
        return f"{tier}-tier floor; estimated {who} spend {_eur(counter.est_spend_eur)} is below it"
    return f"{who} spend {_spend(counter.est_spend_eur)}"


class _CounterFirstStep:
    """The counter-campaign's first step, bound to its opportunity: the inbound state has no
    key for it. It keeps the `CounterBrief` for its detail line."""

    def __init__(self, opportunity_id: int) -> None:
        self.opportunity_id = opportunity_id
        self.counter: CounterBrief | None = None

    def node(self, state: inbound.InboundState) -> Update:
        with closing(connect()) as conn:
            counter = build_counter_brief(
                conn, state["org_id"], self.opportunity_id, state["media_base"]
            )
            brief = inbound.check_brief(conn, state["org_id"], counter.request.brief)
        self.counter = counter
        return {
            "brief": brief,
            "request": counter.request,
            "source": "radar",
            "source_campaign_id": counter.campaign_id,
            "blocked": counter.blocked,
            "match_context": list(counter.match_context),
        }

    def detail(self, state: inbound.InboundState, update: Update) -> str:
        counter = self.counter
        assert counter is not None
        brief: ParsedBrief = update["brief"]
        budget = _eur(brief.budget_eur or 0.0)
        note = _budget_note(counter)
        target = ", ".join([*brief.target_age_bands, *brief.target_countries])
        aim = f" · target {target} from {counter.target_source}" if target else " · no target"
        if counter.same_brand:
            return f"{brief.brand}'s next wave · budget {budget} ({note}){aim}"
        return (
            f"{brief.brand} vs {counter.rival} · budget {budget} ({note}){aim}"
            f" · {len(counter.blocked)} rival creators blocked"
        )


# The run's state needs a request before the first step replaces it with the synthetic one.
_PLACEHOLDER_BRIEF = ParsedBrief(
    target_age_bands=[], target_countries=[], objectives=[], mandatory_messages=[], exclusions=[]
)


BUILD_LOCKS: dict[tuple[int, int], asyncio.Lock] = {}


async def run_counter_campaign(
    org_id: int, opportunity_id: int, today: date, media_base: str, llm: ModelClient
) -> AsyncIterator[RunEvent]:
    """The inbound run on the opportunity's synthetic brief, with `build_synthetic_brief` in
    place of `parse_brief`: one running/done pair per step, the last carrying the offer id.
    The offer is saved with `source = radar` and the rival campaign's id.

    Idempotent: builds of one opportunity run one at a time, and an opportunity that already
    has a radar offer streams a single `save_offer` done event carrying that offer's id, so a
    double click saves one offer. (One process: the lock is not shared between workers.)"""
    key = (org_id, opportunity_id)
    lock = BUILD_LOCKS.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            existing = _existing_offer_id(org_id, opportunity_id)
            if existing is not None:
                yield RunEvent(
                    step="save_offer",
                    status="done",
                    detail=f"Offer {existing} was already built",
                    result_id=existing,
                )
                return
            async for event in _stream_counter_run(org_id, opportunity_id, today, media_base, llm):
                yield event
    finally:
        if not lock.locked() and BUILD_LOCKS.get(key) is lock:
            del BUILD_LOCKS[key]


def _existing_offer_id(org_id: int, opportunity_id: int) -> int | None:
    with closing(connect()) as conn:
        opportunity = get_opportunity(conn, org_id, opportunity_id)
        if opportunity is None:
            return None
        return find_radar_offer(conn, org_id, opportunity.campaign_id, opportunity.brand)


def _stream_counter_run(
    org_id: int, opportunity_id: int, today: date, media_base: str, llm: ModelClient
) -> AsyncIterator[RunEvent]:
    first = _CounterFirstStep(opportunity_id)
    cancelled = threading.Event()
    state: dict[str, Any] = {
        "cancelled": cancelled,
        "org_id": org_id,
        "request": BriefRunRequest(brief=_PLACEHOLDER_BRIEF),
        "today": today,
        "media_base": media_base,
        "llm": llm,
        "source": "radar",
        "source_campaign_id": None,
        "blocked": {},
        "match_context": [],
    }
    graph = inbound.build_inbound_graph(
        (COUNTER_STEPS[0], first.node, first.detail), concepts=False
    )
    return stream_events(graph, state, cancelled)
