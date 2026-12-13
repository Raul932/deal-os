"""Inbound Deal Room nodes: a pasted brief becomes a `ParsedBrief`, the brand's competitors
come from the org's catalog, every candidate's ledger is audited for the brand, creators are
ranked and Tier 1 is picked within budget, Tier 2 adds published Vault slots, the org's
owned events and its suited catalog tracks within the Tier 2 cap, then the offer is assembled
and saved. The functions stay plain; `build_inbound_graph` wires them into LangGraph as
streamed steps."""

import logging
import re
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, NotRequired, TypedDict

from chromadb import Collection as ChromaCollection
from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)
from pydantic import BaseModel, create_model

from app.config import Platform, PricingConfig, load_pricing
from app.graphs.events import RUN_TIMEOUT_S, Update, step, stream_events
from app.models.db import connect
from app.models.schemas import (
    Audience,
    AudienceSource,
    BenchReason,
    BriefRunRequest,
    CompetitorExpansion,
    Exposure,
    Finding,
    InternalAsset,
    InVoiceConcept,
    Offer,
    OfferCreator,
    OfferSource,
    OfferTier,
    ParsedBrief,
    PriceBuild,
    RunEvent,
    ScoreParts,
    Severity,
    Slot,
)
from app.services import offers
from app.services.audience import (
    UNDER18_HARD_CONFIDENCE,
    audience_fit,
    brief_under18_limit,
    creator_audience,
    under18_share,
)
from app.services.brand_fit import BrandFit, brand_fits
from app.services.cache import CacheMissError
from app.services.concepts import generate_concepts
from app.services.content_profile import profile_inputs
from app.services.creator_pricing import (
    NO_BRAND,
    BrandPricing,
    CreatorPrice,
    brand_pricing,
    org_pricing,
    price_creator,
)
from app.services.creators import (
    DEFAULT_COOLDOWN_DAYS,
    EXPOSURE_SELECT,
    NO_TERMS,
    CreatorTerms,
    creator_terms,
    exposure_from_row,
)
from app.services.internal_assets import (
    MAX_TRACKS_PER_DEAL,
    OwnedEvents,
    offered_tracks,
    owned_events,
)
from app.services.llm import ModelClient, call_llm
from app.services.match_score import UNKNOWN_FIT, match_score, why_reasons
from app.services.orgs import catalog_categories, find_sponsor, fold, suggest_sponsor
from app.services.own_assets import list_assets
from app.services.platforms import (
    creator_formats,
    creator_platforms,
    default_deliverables,
    main_platform,
)
from app.services.pricing import (
    offer_total,
    tier2_cap,
)
from app.services.severity import (
    SAFETY_HARD_CONFIDENCE,
    SAFETY_WINDOW_DAYS,
    AskingBrand,
    age_days,
    creator_severity,
    excluded_categories,
    finding_order,
    matching_exclusion,
    severity,
)
from app.services.vault import query_vault
from app.services.vectors import transcripts_collection
from app.services.voice import brief_query, category_affinity, tone_fits, tone_summaries

logger = logging.getLogger(__name__)

_NUMBER = re.compile(r"\d[\d.,]*\d|\d")
_GROUPED = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_CURRENCY = re.compile(r"€|\beur\b|\beuro", re.IGNORECASE)
_MULTIPLIER = re.compile(r"\s?(k|mii)\b", re.IGNORECASE)


def _amount(token: str) -> float | None:
    """A Romanian or English number: "40.000" and "40,000" are 40000, "1,5" is 1.5."""
    if _GROUPED.fullmatch(token):
        return float(re.sub(r"[.,]", "", token))
    try:
        return float(token.replace(",", "."))
    except ValueError:
        return None


def _states_euro_budget(text: str, budget: float) -> bool:
    """True if `text` has `budget` written next to EUR, € or euro."""
    for match in _NUMBER.finditer(text):
        value = _amount(match.group())
        if value is None:
            continue
        end = match.end()
        multiplier = _MULTIPLIER.match(text, end)
        if multiplier:
            value *= 1000
            end = multiplier.end()
        if abs(value - budget) > 0.005:
            continue
        before = text[max(0, match.start() - 8) : match.start()]
        after = text[end : end + 10]
        if _CURRENCY.search(before) or _CURRENCY.search(after):
            return True
    return False


# Fields no model is ever asked for: the under-18 limit, and the Radar build's default-target flag.
_NOT_ASKED = frozenset({"max_under18_share", "target_default"})

# The model's schema is `ParsedBrief` without the under-18 limit: the request, and so the LLM
# cache key of every cached brief, stays unchanged.
_LlmBrief: type[BaseModel] = create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
    "ParsedBrief",
    **{  # pyright: ignore[reportArgumentType]
        name: (info.annotation, info)
        for name, info in ParsedBrief.model_fields.items()
        if name not in _NOT_ASKED
    },
)

# The older requests, for a parse cached before them. Each is built from an explicit field list
# (never from ParsedBrief's fields), so a field added later cannot change its schema and so the
# cache key it was recorded under.
_V169_FIELDS = frozenset(ParsedBrief.model_fields) - _NOT_ASKED - {"objective_stage"}


def _older_brief(name: str, drop: set[str]) -> type[BaseModel]:
    return create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
        name,
        **{  # pyright: ignore[reportArgumentType]
            field: (info.annotation, info)
            for field, info in ParsedBrief.model_fields.items()
            if field in _V169_FIELDS and field not in drop
        },
    )


# The request of #169 to #172: `creators_wanted`, no stage (`parse_brief_v169.md`).
V169Brief: type[BaseModel] = _older_brief("ParsedBrief", set())
# The request before #131 added `creators_wanted`: its prompt (`parse_brief_legacy.md`) and
# schema. A brief parse cached then still replays under DEMO_MODE (`parse_brief`).
LegacyBrief: type[BaseModel] = _older_brief("ParsedBrief", {"creators_wanted"})

_UNDER18_LIMIT = re.compile(
    r"(?:under[\s-]?18|below 18|minors)[^.%\d]{0,60}?"
    r"(?:below|under|less than|at most|no more than|max(?:imum)?(?: of)?|up to|<=?|≤)\s*"
    r"(\d{1,3}(?:[.,]\d+)?)\s*%",
    re.IGNORECASE,
)


def _under18_limit_in(text: str) -> float | None:
    """The under-18 share the brief caps ("Audience under 18 must be below 10%" → 0.1)."""
    match = _UNDER18_LIMIT.search(text)
    if match is None:
        return None
    value = float(match.group(1).replace(",", ".")) / 100
    return value if 0 <= value <= 1 else None


def parse_brief(
    conn: sqlite3.Connection, org_id: int, text: str, *, client: ModelClient | None = None
) -> ParsedBrief:
    """Parses brief text with the fast tier. A brand found in the catalog takes the catalog's
    spelling and category; otherwise a category outside the catalog becomes null. A budget the
    text does not state in euros becomes null. A pattern, not the model, reads the under-18
    limit, so the model's request and its cache key stay as they were."""
    categories = catalog_categories(conn, org_id)
    variables = {"categories": ", ".join(categories) or "(none)"}
    answer: BaseModel
    try:
        answer = call_llm("parse_brief", text, _LlmBrief, client=client, variables=variables)
    except CacheMissError:
        # DEMO_MODE: a parse cached before #131's stage asked for none (#169 to #172), or before
        # its creator count too. Replay it, with those fields left empty. Without one the miss
        # stands (503).
        try:
            answer = call_llm(
                "parse_brief",
                text,
                V169Brief,
                client=client,
                variables=variables,
                prompt_file="parse_brief_v169",
            )
        except CacheMissError:
            answer = call_llm(
                "parse_brief",
                text,
                LegacyBrief,
                client=client,
                variables=variables,
                prompt_file="parse_brief_legacy",
            )
    brief = ParsedBrief.model_validate(
        {**answer.model_dump(), "max_under18_share": _under18_limit_in(text)}
    )
    sponsor = find_sponsor(conn, org_id, brief.brand) if brief.brand else None
    if sponsor is not None:
        brand, category = sponsor.brand, sponsor.category
    else:
        brand = brief.brand
        category = brief.category if brief.category in categories else None
    budget = brief.budget_eur
    if budget is not None and not _states_euro_budget(text, budget):
        budget = None
    return brief.model_copy(
        update={
            "brand": brand,
            "category": category,
            "budget_eur": budget,
            "target_countries": [c.strip().upper() for c in brief.target_countries],
        }
    )


def expand_competitors(
    conn: sqlite3.Connection,
    org_id: int,
    brand: str | None,
    *,
    client: ModelClient | None = None,
    suggest: bool = True,
) -> CompetitorExpansion | None:
    """The brand's competitor set from the org's catalog. A brand outside the catalog gets the
    model's suggestion (`suggest_sponsor`, the same call as the Setup screen's), which is not
    saved, unless `suggest` is False (the user's chips are the list): then None. None also
    without a brand. LLM errors propagate: a run must not go on with no competitors, which
    would hide a Hard Block."""
    if not brand:
        return None
    sponsor = find_sponsor(conn, org_id, brand)
    if sponsor is None:
        return suggest_sponsor(brand, client=client) if suggest else None
    return CompetitorExpansion(
        category=sponsor.category,
        competitors=sponsor.competitors,
        adjacent_categories=sponsor.adjacent_categories,
        cooldown_days=sponsor.cooldown_days,
        name_variants=sponsor.name_variants,
    )


def asking_brand(
    conn: sqlite3.Connection,
    org_id: int,
    brief: ParsedBrief,
    expansion: CompetitorExpansion | None,
    competitors: Sequence[str] | None = None,
) -> AskingBrand:
    """The run's brand for severity. `competitors` (the user's chips) replaces the catalog's
    list. The brand and every competitor are resolved through the org's catalog, so their
    canonical names and name variants all match the ledger's spelling. An unknown brand has
    no competitors and the default cooldown."""
    if brief.brand is None:
        raise ValueError("the brief needs a brand")
    listed = (
        competitors if competitors is not None else (expansion.competitors if expansion else [])
    )
    own = find_sponsor(conn, org_id, brief.brand)
    brand = own.brand if own else brief.brand
    names = [*(expansion.name_variants if expansion else []), *(own.name_variants if own else [])]
    competitor_names: list[str] = []
    cooldowns: dict[str, int] = {}
    for listed_name in listed:
        rival = find_sponsor(conn, org_id, listed_name)
        spellings = [listed_name, *((rival.brand, *rival.name_variants) if rival else ())]
        competitor_names.extend(spellings)
        if rival:
            cooldowns.update({fold(n): rival.cooldown_days for n in spellings})
    return AskingBrand(
        brand=brand,
        name_variants=tuple(dict.fromkeys(n for n in names if fold(n) != fold(brand))),
        competitors=tuple(dict.fromkeys(competitor_names)),
        cooldown_days=expansion.cooldown_days if expansion else DEFAULT_COOLDOWN_DAYS,
        exclusions=tuple(brief.exclusions),
        competitor_cooldowns=cooldowns,
    )


@dataclass
class CreatorAudit:
    creator_id: int
    severity: Severity
    findings: list[Finding]  # worst first, newest first within a level


def audit_exposures(
    conn: sqlite3.Connection,
    org_id: int,
    creator_ids: Sequence[int],
    asking: AskingBrand,
    today: date,
    media_base: str,
) -> dict[int, CreatorAudit]:
    """Every candidate's ledger, read in one query inside the org, judged for the asking
    brand. Every id gets an entry: `clean` with no findings when nothing is relevant."""
    findings: dict[int, list[Finding]] = {cid: [] for cid in creator_ids}
    if creator_ids:
        marks = ", ".join("?" for _ in creator_ids)
        rows = conn.execute(
            EXPOSURE_SELECT + f" WHERE c.org_id = ? AND b.creator_id IN ({marks})"
            " ORDER BY b.posted_at DESC, b.id DESC",
            (org_id, *creator_ids),
        ).fetchall()
        for row in rows:
            finding = severity(exposure_from_row(row, media_base), asking, today)
            if finding is not None:
                findings[row["creator_id"]].append(finding)
    audits: dict[int, CreatorAudit] = {}
    for cid, found in findings.items():
        found.sort(key=finding_order)
        audits[cid] = CreatorAudit(cid, creator_severity(found), found)
    return audits


def force_blocks(
    audits: Mapping[int, CreatorAudit], blocked: Mapping[int, Finding]
) -> dict[int, CreatorAudit]:
    """The audits with each blocked creator's finding put first and their severity set to
    `hard_block`, so `select_tier1` sets them aside with that evidence. Ids that were not
    audited (not indexed) are ignored. The input audits are not changed. The forced finding
    leads the audit's list, but later steps may reorder findings (an under-18 finding can come
    before it on an excluded creator), so read all of a creator's findings for the evidence."""
    forced = dict(audits)
    for cid, finding in blocked.items():
        audit = audits.get(cid)
        if audit is not None:
            forced[cid] = CreatorAudit(cid, "hard_block", [finding, *audit.findings])
    return forced


@dataclass(frozen=True)
class Candidate:
    creator_id: int
    name: str
    median_views_10: int
    default_cpm_eur: float | None
    match_score: float
    score_parts: ScoreParts
    audience: Audience | None = None
    notes: tuple[str, ...] = ()  # Soft Warning texts from the audience check
    terms: CreatorTerms = NO_TERMS
    brand_fit: BrandFit | None = None  # the model's judgement against the brief (#131)


@dataclass(frozen=True)
class ExcludedCreator:
    creator_id: int
    name: str
    exclusion: str  # the brief's tag that matched
    exposure_id: int


@dataclass(frozen=True)
class AudienceExclusion:
    """A creator whose under-18 audience share is above the brief's limit."""

    creator_id: int
    name: str
    under18_share: float
    limit: float
    source: AudienceSource
    confidence: float | None
    audience: Audience | None = None


@dataclass(frozen=True)
class RefusedCreator:
    """A creator who refuses the brand's category."""

    creator_id: int
    name: str
    category: str
    median_views_10: int
    terms: CreatorTerms
    audience: Audience | None = None
    default_cpm_eur: float | None = None


@dataclass
class MatchResult:
    candidates: list[Candidate]  # ranked, best first
    excluded: list[ExcludedCreator]
    not_indexed: list[str]  # names
    audience_excluded: list[AudienceExclusion] = field(default_factory=lambda: [])
    refused: list[RefusedCreator] = field(default_factory=lambda: [])


def _share(value: float | None, best: float) -> float:
    return (value or 0.0) / best if best > 0 else 0.0


ACTIVITY_WINDOW_DAYS = 28


def recent_posts_per_week(conn: sqlite3.Connection, creator_id: int, today: date) -> float:
    """Posts per week over the 28 days ending `today`, so a creator gone quiet scores 0."""
    start = (today - timedelta(days=ACTIVITY_WINDOW_DAYS - 1)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM content_items"
        " WHERE creator_id = ? AND posted_at >= ? AND posted_at < ?",
        (creator_id, start, end),
    ).fetchone()
    return row["n"] / (ACTIVITY_WINDOW_DAYS / 7)


def match_creators(
    conn: sqlite3.Connection,
    org_id: int,
    exclusions: Sequence[str],
    today: date,
    indexed_ids: Collection[int] | None = None,
    *,
    target_age_bands: Sequence[str] = (),
    target_countries: Sequence[str] = (),
    under18_limit: float | None = None,
    category: str | None = None,
    affinities: Mapping[int, float] | None = None,
    tone_fits: Mapping[int, float] | None = None,
    brand_fits: Mapping[int, BrandFit] | None = None,
) -> MatchResult:
    """The org's indexed creators ranked on brand fit (0.35, from `brand_fits`), audience fit
    (0.30), engagement momentum (0.15), category affinity (0.10, from `affinities`) and tone
    fit (0.10, from `tone_fits`), scaled to 0-1 by the weights in use (`match_score`). A
    creator missing from `affinities` or `tone_fits` is scored without that part; one missing
    from a non-empty `brand_fits` scores a neutral brand fit of `UNKNOWN_FIT` (its parts keep
    it unknown), and with `brand_fits` empty (the judge unavailable) nobody has the part. A
    creator without audience data counts as fit 0.5; a verified audience beats the estimate. A
    creator with a ledger exposure in an excluded category within 180 days is not a candidate,
    except for a `safety_risk` below the Hard Block confidence: that one stays a candidate and
    the audit rates it a Soft Warning. With `under18_limit`, a creator whose audience data puts
    more than that share under 18 is not a candidate either; no audience data never excludes.
    A creator who refuses `category` is not a candidate: they go to `refused`, unless a ledger
    exclusion already rules them out.
    Ties are broken by name, then id, so the ranking is deterministic.
    With `indexed_ids`, only those creators count as indexed: the run passes the same snapshot
    to the audit, so a creator indexed mid-run is never a candidate without an audit."""
    rows = conn.execute(
        "SELECT id, name, median_views_10, comments_to_views, default_cpm_eur,"
        " verified_audience_json, estimated_audience_json,"
        " is_premium, base_fee_eur, refused_categories_json, category_factors_json FROM creators"
        " WHERE org_id = ? ORDER BY name COLLATE NOCASE, id",
        (org_id,),
    ).fetchall()
    snapshot = None if indexed_ids is None else set(indexed_ids)

    def is_indexed(r: sqlite3.Row) -> bool:
        return r["median_views_10"] is not None and (snapshot is None or r["id"] in snapshot)

    not_indexed = [r["name"] for r in rows if not is_indexed(r)]
    indexed = [r for r in rows if is_indexed(r)]

    indexed_ids = {r["id"] for r in indexed}
    hits: dict[int, ExcludedCreator] = {}
    categories = sorted(excluded_categories(exclusions))
    if categories and indexed:
        marks = ", ".join("?" for _ in categories)
        exposure_rows = conn.execute(
            "SELECT b.id, b.creator_id, c.name, b.category, b.posted_at"
            " FROM brand_exposures b JOIN creators c ON c.id = b.creator_id"
            f" WHERE c.org_id = ? AND b.in_catalog = 1 AND LOWER(b.category) IN ({marks})"
            " AND (b.exposure_type != 'safety_risk' OR COALESCE(b.confidence, 0) >= ?)"
            " ORDER BY b.posted_at DESC, b.id DESC",
            (org_id, *categories, SAFETY_HARD_CONFIDENCE),
        ).fetchall()
        for r in exposure_rows:
            if r["creator_id"] in hits or r["creator_id"] not in indexed_ids:
                continue
            if age_days(datetime.fromisoformat(r["posted_at"]), today) > SAFETY_WINDOW_DAYS:
                continue
            tag = matching_exclusion(r["category"], exclusions)
            if tag is not None:
                hits[r["creator_id"]] = ExcludedCreator(r["creator_id"], r["name"], tag, r["id"])

    terms = {r["id"]: creator_terms(r) for r in indexed}
    refused: list[RefusedCreator] = []
    if category is not None:
        for r in indexed:
            t = terms[r["id"]]
            if r["id"] not in hits and category in t.refused_categories:
                refused.append(
                    RefusedCreator(
                        r["id"],
                        r["name"],
                        category,
                        r["median_views_10"],
                        t,
                        creator_audience(r),
                        r["default_cpm_eur"],
                    )
                )
    refused_ids = {x.creator_id for x in refused}

    audiences = {
        r["id"]: creator_audience(r)
        for r in indexed
        if r["id"] not in hits and r["id"] not in refused_ids
    }
    over_limit: list[AudienceExclusion] = []
    notes: dict[int, tuple[str, ...]] = {}
    if under18_limit is not None:
        for r in indexed:
            if r["id"] in hits or r["id"] in refused_ids:
                continue
            audience = audiences.get(r["id"])
            share = under18_share(audience) if audience is not None else None
            if audience is None or share is None:
                notes[r["id"]] = ("Under-18 share unknown (no audience data)",)
            elif share > under18_limit:
                exclusion = AudienceExclusion(
                    r["id"],
                    r["name"],
                    share,
                    under18_limit,
                    audience.source,
                    audience.confidence,
                    audience,
                )
                if (
                    audience.source == "verified"
                    or (audience.confidence or 0.0) >= UNDER18_HARD_CONFIDENCE
                ):
                    over_limit.append(exclusion)
                else:  # a low-confidence estimate only warns, like safety_risk below 0.8
                    notes[r["id"]] = (under18_reason(exclusion) + ": low confidence",)
    out = set(hits) | refused_ids | {x.creator_id for x in over_limit}
    pool = [r for r in indexed if r["id"] not in out]
    activity = {r["id"]: recent_posts_per_week(conn, r["id"], today) for r in pool}
    best_er = max((r["comments_to_views"] or 0.0 for r in pool), default=0.0)
    best_ppw = max((p or 0.0 for p in activity.values()), default=0.0)
    candidates: list[Candidate] = []
    for r in pool:
        fit = (brand_fits or {}).get(r["id"])
        momentum = round(
            0.5 * _share(r["comments_to_views"], best_er)
            + 0.5 * _share(activity[r["id"]], best_ppw),
            4,
        )
        parts = ScoreParts(
            audience_fit=audience_fit(audiences[r["id"]], target_age_bands, target_countries),
            engagement_momentum=momentum,
            category_affinity=(affinities or {}).get(r["id"]),
            tone_fit=(tone_fits or {}).get(r["id"]),
            brand_fit=fit.fit / 10 if fit is not None else None,
        )
        # Once the judge has answered, a creator it did not judge (no content profile, or left
        # out of its answer) scores a neutral brand fit, so the missing 0.35 part cannot lift
        # it above a creator the model rated below average. The card still shows "unknown".
        scored = (
            parts.model_copy(update={"brand_fit": UNKNOWN_FIT})
            if brand_fits and fit is None
            else parts
        )
        candidates.append(
            Candidate(
                creator_id=r["id"],
                name=r["name"],
                median_views_10=r["median_views_10"],
                default_cpm_eur=r["default_cpm_eur"],
                match_score=match_score(scored),
                score_parts=parts,
                audience=audiences[r["id"]],
                notes=notes.get(r["id"], ()),
                terms=terms[r["id"]],
                brand_fit=fit,
            )
        )
    candidates.sort(key=lambda c: (-c.match_score, c.name.casefold(), c.creator_id))
    excluded = sorted(hits.values(), key=lambda e: (e.name.casefold(), e.creator_id))
    return MatchResult(candidates, excluded, not_indexed, over_limit, refused)


@dataclass(frozen=True)
class PricedCandidate:
    candidate: Candidate
    audit: CreatorAudit
    cpm_eur: float
    price_eur: float
    build: PriceBuild | None = None
    bench_reason: BenchReason | None = None  # set on a benched candidate (#131)


@dataclass
class Tier1Pick:
    picked: list[PricedCandidate]
    blocked: list[PricedCandidate]  # hard_block, with their findings and evidence
    benched: list[PricedCandidate]  # not picked, each with its `bench_reason`
    total_eur: float  # offer_total of picked
    note: str | None = None  # no strong fit, or fewer than the brief wanted


NO_STRONG_FIT = "No strong fit: these are the closest"


def _walk(
    priced: Sequence[PricedCandidate],
    budget_eur: float,
    limit: int,
    good_fit_min: float | None,
    fallback: bool = False,
) -> Tier1Pick:
    """One greedy pass in rank order. `good_fit_min` None makes every candidate eligible. A
    fallback pass benches everyone it does not pick as `weak_fit`."""
    pick = Tier1Pick([], [], [], 0.0)
    for p in priced:
        if p.audit.severity == "hard_block":
            pick.blocked.append(p)
            continue
        eligible = good_fit_min is None or p.candidate.match_score >= good_fit_min
        total = offer_total([*(x.price_eur for x in pick.picked), p.price_eur])
        if eligible and len(pick.picked) < limit and total <= budget_eur:
            pick.picked.append(p)
            pick.total_eur = total
            continue
        reason: BenchReason = (
            "weak_fit"
            if fallback or not eligible
            else "not_needed"
            if len(pick.picked) >= limit
            else "over_budget"
        )
        pick.benched.append(replace(p, bench_reason=reason))
    return pick


def select_tier1(
    candidates: Sequence[Candidate],
    audits: Mapping[int, CreatorAudit],
    budget_eur: float,
    cfg: PricingConfig | None = None,
    *,
    brand: BrandPricing = NO_BRAND,
    wanted: int | None = None,
) -> Tier1Pick:
    """Greedy in rank order (#131): a hard-blocked creator is set aside; anyone else is picked
    while the list is short of its limit, they are eligible and the offer total stays within
    budget; the others are benched with the first reason that applies: `weak_fit` (not
    eligible), `not_needed` (the list is full), `over_budget`.

    With `wanted` (the brief's number) the limit is that number and everyone is eligible; when
    fewer fit, the pick says so. Without it, only good fits (match score at least
    `selection.good_fit_min`) are eligible, at most `selection.max_creators`; when no candidate
    is a good fit within the budget (none at that score, or only over-budget ones), the top
    `selection.fallback_creators` affordable are picked with the note "No strong fit: these are
    the closest". A candidate with no audit raises KeyError: never clean by
    default."""
    cfg = cfg or load_pricing()
    sel = cfg.selection
    priced: list[PricedCandidate] = []
    for candidate in candidates:
        audit = audits[candidate.creator_id]
        price = price_creator(
            candidate.median_views_10, candidate.default_cpm_eur, candidate.terms, brand, cfg
        )
        priced.append(
            PricedCandidate(candidate, audit, price.cpm_eur, price.price_eur, price.build)
        )
    if wanted is not None:
        pick = _walk(priced, budget_eur, wanted, None)
        if len(pick.picked) < wanted:
            pick.note = (
                f"Only {len(pick.picked)} of the {wanted} creators wanted fit this brief and budget"
            )
        return pick
    pick = _walk(priced, budget_eur, sel.max_creators, sel.good_fit_min)
    if not pick.picked and any(p.audit.severity != "hard_block" for p in priced):
        # No good fit, or the good fits are all over budget: the closest within budget, so the
        # offer is never empty while someone affordable exists.
        closest = _walk(priced, budget_eur, sel.fallback_creators, None, fallback=True)
        if closest.picked:
            closest.note = NO_STRONG_FIT
            return closest
    return pick


@dataclass
class Tier2Pick:
    slots: list[Slot]
    internal_assets: list[InternalAsset]
    total_eur: float  # offer_total of Tier 1's total and every picked price
    cap_eur: float


def select_tier2(
    tier1_total: float,
    slots: Sequence[Slot],
    events: Sequence[InternalAsset],
    budget_eur: float,
    cfg: PricingConfig | None = None,
    *,
    tracks: Sequence[InternalAsset] = (),
) -> Tier2Pick:
    """Tier 1 plus the group's own inventory, greedy: Vault slots in the given order, then
    owned events, then catalog tracks (#141), at most `MAX_TRACKS_PER_DEAL` of them. An item
    is added while the total stays within tier2_budget_multiplier × budget; one that does not
    fit is skipped and the walk goes on."""
    cap = tier2_cap(budget_eur, cfg)
    pick = Tier2Pick([], [], offer_total([tier1_total]), cap)
    prices = [tier1_total]

    def fits(price: float) -> bool:
        total = offer_total([*prices, price])
        if total > cap:
            return False
        prices.append(price)
        pick.total_eur = total
        return True

    pick.slots = [s for s in slots if fits(s.value_eur)]
    pick.internal_assets = [e for e in events if fits(e.price_eur)]
    taken = 0
    for track in tracks:
        if taken == MAX_TRACKS_PER_DEAL:
            break
        if fits(track.price_eur):
            pick.internal_assets.append(track)
            taken += 1
    return pick


# --- The run beyond #10: check the brief, price its exclusions, assemble the offer -------


def check_brief(conn: sqlite3.Connection, org_id: int, brief: ParsedBrief) -> ParsedBrief:
    """The run's first step. The brief arrives parsed and edited, so nothing is parsed here:
    it needs a brand and a euro budget, a catalog brand takes the catalog's spelling and
    category, and the countries are upper-cased."""
    if not brief.brand:
        raise ValueError("The brief needs a brand")
    if brief.budget_eur is None:
        raise ValueError("The brief needs a budget in euros")
    sponsor = find_sponsor(conn, org_id, brief.brand)
    brand, category = (
        (sponsor.brand, sponsor.category) if sponsor else (brief.brand, brief.category)
    )
    return brief.model_copy(
        update={
            "brand": brand,
            "category": category,
            "target_countries": [c.strip().upper() for c in brief.target_countries],
        }
    )


@dataclass(frozen=True)
class PricedExclusion:
    excluded: ExcludedCreator
    exposure: Exposure  # the ledger row that hit the brief's exclusion
    median_views_10: int
    cpm_eur: float
    price_eur: float
    build: PriceBuild | None = None


def price_excluded(
    conn: sqlite3.Connection,
    org_id: int,
    excluded: Sequence[ExcludedCreator],
    media_base: str,
    cfg: PricingConfig | None = None,
    *,
    brand: BrandPricing = NO_BRAND,
) -> list[PricedExclusion]:
    """The creators the brief's exclusions rule out, priced like any candidate so the offer
    shows what they would cost. A creator or exposure outside the org is dropped."""
    if not excluded:
        return []
    exposure_ids = [e.exposure_id for e in excluded]
    marks = ", ".join("?" for _ in exposure_ids)
    exposures = {
        row["id"]: exposure_from_row(row, media_base)
        for row in conn.execute(
            EXPOSURE_SELECT + f" WHERE c.org_id = ? AND b.id IN ({marks})",
            (org_id, *exposure_ids),
        ).fetchall()
    }
    creator_ids = [e.creator_id for e in excluded]
    marks = ", ".join("?" for _ in creator_ids)
    metrics = _metrics(conn, org_id, creator_ids)
    cfg = cfg or load_pricing()
    priced: list[PricedExclusion] = []
    for e in excluded:
        exposure, row = exposures.get(e.exposure_id), metrics.get(e.creator_id)
        if exposure is None or row is None:
            continue
        views: int = row["median_views_10"]
        p = price_creator(views, row["default_cpm_eur"], creator_terms(row), brand, cfg)
        priced.append(PricedExclusion(e, exposure, views, p.cpm_eur, p.price_eur, p.build))
    return priced


def _metrics(
    conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]
) -> dict[int, sqlite3.Row]:
    """creator id → the row `price_creator` needs, for the org's indexed creators."""
    marks = ", ".join("?" for _ in creator_ids)
    return {
        row["id"]: row
        for row in conn.execute(
            "SELECT id, median_views_10, default_cpm_eur, is_premium, base_fee_eur,"
            " refused_categories_json, category_factors_json FROM creators"
            f" WHERE org_id = ? AND id IN ({marks}) AND median_views_10 IS NOT NULL",
            (org_id, *creator_ids),
        ).fetchall()
    }


@dataclass(frozen=True)
class PricedAudienceExclusion:
    excluded: AudienceExclusion
    median_views_10: int
    cpm_eur: float
    price_eur: float
    build: PriceBuild | None = None


def price_audience_excluded(
    conn: sqlite3.Connection,
    org_id: int,
    excluded: Sequence[AudienceExclusion],
    cfg: PricingConfig | None = None,
    *,
    brand: BrandPricing = NO_BRAND,
) -> list[PricedAudienceExclusion]:
    """The creators over the brief's under-18 limit, priced like any candidate. A creator
    outside the org or not indexed is dropped."""
    if not excluded:
        return []
    metrics = _metrics(conn, org_id, [e.creator_id for e in excluded])
    cfg = cfg or load_pricing()
    priced: list[PricedAudienceExclusion] = []
    for e in excluded:
        row = metrics.get(e.creator_id)
        if row is None:
            continue
        views: int = row["median_views_10"]
        p = price_creator(views, row["default_cpm_eur"], creator_terms(row), brand, cfg)
        priced.append(PricedAudienceExclusion(e, views, p.cpm_eur, p.price_eur, p.build))
    return priced


@dataclass(frozen=True)
class PricedRefusal:
    refused: RefusedCreator
    price: CreatorPrice


def price_refused(
    refused: Sequence[RefusedCreator], brand: BrandPricing, cfg: PricingConfig | None = None
) -> list[PricedRefusal]:
    """The creators who refuse the brand's category, priced at what they would have cost, so
    the offer shows it."""
    cfg = cfg or load_pricing()
    return [
        PricedRefusal(x, price_creator(x.median_views_10, x.default_cpm_eur, x.terms, brand, cfg))
        for x in refused
    ]


def refusal_reason(name: str, category: str) -> str:
    return f"{name} does not work with {category} brands"


def under18_reason(e: AudienceExclusion) -> str:
    """E.g. "Under-18 audience 34% (estimated, confidence 0.70) is above the brief's 10%
    limit"."""
    basis = e.source if e.confidence is None else f"{e.source}, confidence {e.confidence:.2f}"
    return (
        f"Under-18 audience {e.under18_share:.0%} ({basis}) is above the brief's"
        f" {e.limit:.0%} limit"
    )


@dataclass(frozen=True)
class _Profile:
    avatar_url: str | None
    entity_name: str | None
    platforms: list[Platform]  # the platforms the creator has a handle for (#131)


_NO_PROFILE = _Profile(None, None, [])


def _profiles(
    conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]
) -> dict[int, _Profile]:
    """creator id → avatar, entity name and the platforms with a handle, inside the org."""
    if not creator_ids:
        return {}
    marks = ", ".join("?" for _ in creator_ids)
    rows = conn.execute(
        "SELECT c.id, c.avatar_url, e.name AS entity_name, c.youtube_channel_id,"
        " c.youtube_handle, c.tiktok_handle, c.instagram_handle"
        " FROM creators c LEFT JOIN entities e ON e.id = c.entity_id"
        f" WHERE c.org_id = ? AND c.id IN ({marks})",
        (org_id, *creator_ids),
    ).fetchall()
    return {
        r["id"]: _Profile(r["avatar_url"], r["entity_name"], creator_platforms(r)) for r in rows
    }


def assemble_offer(
    conn: sqlite3.Connection,
    org_id: int,
    brief: ParsedBrief,
    expansion: CompetitorExpansion | None,
    asking: AskingBrand,
    tier1: Tier1Pick,
    audits: Mapping[int, CreatorAudit],
    exclusions: Sequence[PricedExclusion],
    today: date,
    now: datetime,
    chips: Sequence[str] | None = None,
    audience_exclusions: Sequence[PricedAudienceExclusion] = (),
    *,
    tier2: Tier2Pick,
    concepts: Mapping[int, Sequence[InVoiceConcept]] | None = None,
    source: OfferSource = "brief",
    source_campaign_id: int | None = None,
    refusals: Sequence[PricedRefusal] = (),
    brand_fits: Mapping[int, BrandFit] | None = None,
) -> Offer:
    """The offer before it is saved (id 0, no share token). Tier 1 holds the picked creators
    then the benched ones with their `bench_reason`, each in rank order, and the pick's note
    is the offer's `selection_note`; `excluded` holds the hard-blocked ones, the
    brief's exclusion hits, the creators who refuse the category, then the creators
    over the brief's under-18 limit. Tier 1's total
    is the sum of the included prices, to the cent. Tier 2 holds Tier 1's creators plus the
    picked slots and owned events, at `tier2`'s total. The offer lists the user's competitor
    chips if sent, else the catalog's competitors: `asking.competitors` also holds every
    spelling of each. Included Tier 1 creators carry their `concepts`; every other creator has
    none. Every creator carries the model's brand fit and reason when it has one: a candidate
    its own, any other creator the one in `brand_fits`. Every Tier 1 creator carries its main
    platform, the formats it can deliver and the default package: 1 post in the main format,
    at its price (#131)."""
    ids = [
        *(p.candidate.creator_id for p in (*tier1.picked, *tier1.benched, *tier1.blocked)),
        *(x.excluded.creator_id for x in exclusions),
        *(x.excluded.creator_id for x in audience_exclusions),
        *(x.refused.creator_id for x in refusals),
    ]
    profiles = _profiles(conn, org_id, ids)
    ranked = sorted(
        (p.candidate for p in (*tier1.picked, *tier1.benched)),
        key=lambda c: (-c.match_score, c.name.casefold(), c.creator_id),
    )
    rank = {c.creator_id: i for i, c in enumerate(ranked, 1)}

    def why(c: Candidate) -> list[str]:
        return why_reasons(
            c.score_parts,
            c.brand_fit.fit if c.brand_fit is not None else None,
            c.audience,
            brief.target_age_bands,
            brief.target_countries,
            rank=rank[c.creator_id],
            total=len(ranked),
            target_default=brief.target_default,
        )

    def fit_of(creator_id: int, fit: BrandFit | None = None) -> dict[str, Any]:
        found = fit or (brand_fits or {}).get(creator_id)
        if found is None:
            return {}
        return {"brand_fit": found.fit, "brand_fit_reason": found.reason}

    pricing_cfg = load_pricing()

    def package_of(p: PricedCandidate, profile: _Profile) -> dict[str, Any]:
        """A Tier 1 creator's main platform, formats and default package (#131)."""
        main = main_platform(conn, p.candidate.creator_id)
        return {
            "main_platform": main,
            "formats": creator_formats(profile.platforms, main, pricing_cfg),
            "deliverables": default_deliverables(main, p.price_eur, pricing_cfg),
        }

    def from_pick(p: PricedCandidate, included: bool, in_tier1: bool = True) -> OfferCreator:
        c = p.candidate
        profile = profiles.get(c.creator_id, _NO_PROFILE)
        findings = sorted(
            [*p.audit.findings, *(Finding(severity="soft_warning", reason=n) for n in c.notes)],
            key=finding_order,
        )
        return OfferCreator(
            creator_id=c.creator_id,
            name=c.name,
            avatar_url=profile.avatar_url,
            entity_name=profile.entity_name,
            match_score=c.match_score,
            score_parts=c.score_parts,
            severity=creator_severity(findings),
            findings=findings,
            audience=c.audience,
            median_views_10=c.median_views_10,
            cpm_eur=p.cpm_eur,
            price_eur=p.price_eur,
            included=included,
            concepts=list((concepts or {}).get(c.creator_id, [])) if included else [],
            pricing_mode=p.build.mode if p.build else "cpm",
            price_build=p.build,
            **fit_of(c.creator_id, c.brand_fit),
            bench_reason=p.bench_reason,
            # "Why this creator" only for an included creator: a benched one keeps its bench reason
            why=why(c) if included else [],
            **(package_of(p, profile) if in_tier1 else {}),
        )

    def from_exclusion(x: PricedExclusion) -> OfferCreator:
        e, exposure = x.excluded, x.exposure
        hit = Finding(
            severity="hard_block",
            reason=f"The brief excludes '{e.exclusion}': {exposure.brand} ({exposure.category})"
            f" post {age_days(exposure.posted_at, today)} days ago",
            exposure=exposure,
        )
        audit = audits.get(e.creator_id)
        profile = profiles.get(e.creator_id, _NO_PROFILE)
        return OfferCreator(
            creator_id=e.creator_id,
            name=e.name,
            avatar_url=profile.avatar_url,
            entity_name=profile.entity_name,
            match_score=0.0,
            score_parts=ScoreParts(),
            severity="hard_block",
            findings=[hit, *(audit.findings if audit else [])],
            median_views_10=x.median_views_10,
            cpm_eur=x.cpm_eur,
            price_eur=x.price_eur,
            included=False,
            concepts=[],
            pricing_mode=x.build.mode if x.build else "cpm",
            price_build=x.build,
            **fit_of(e.creator_id),
        )

    def from_refusal(x: PricedRefusal) -> OfferCreator:
        r = x.refused
        hit = Finding(
            severity="hard_block", reason=refusal_reason(r.name, r.category), exposure=None
        )
        audit = audits.get(r.creator_id)
        profile = profiles.get(r.creator_id, _NO_PROFILE)
        return OfferCreator(
            creator_id=r.creator_id,
            name=r.name,
            avatar_url=profile.avatar_url,
            entity_name=profile.entity_name,
            match_score=0.0,
            score_parts=ScoreParts(),
            severity="hard_block",
            findings=[hit, *(audit.findings if audit else [])],
            audience=r.audience,
            median_views_10=r.median_views_10,
            cpm_eur=x.price.cpm_eur,
            price_eur=x.price.price_eur,
            included=False,
            concepts=[],
            pricing_mode=x.price.build.mode,
            price_build=x.price.build,
            **fit_of(r.creator_id),
        )

    def from_audience(x: PricedAudienceExclusion) -> OfferCreator:
        e = x.excluded
        hit = Finding(severity="hard_block", reason=under18_reason(e), exposure=None)
        audit = audits.get(e.creator_id)
        profile = profiles.get(e.creator_id, _NO_PROFILE)
        return OfferCreator(
            creator_id=e.creator_id,
            name=e.name,
            avatar_url=profile.avatar_url,
            entity_name=profile.entity_name,
            match_score=0.0,
            score_parts=ScoreParts(),
            severity="hard_block",
            findings=[hit, *(audit.findings if audit else [])],
            audience=e.audience,
            median_views_10=x.median_views_10,
            cpm_eur=x.cpm_eur,
            price_eur=x.price_eur,
            included=False,
            concepts=[],
            pricing_mode=x.build.mode if x.build else "cpm",
            price_build=x.build,
            **fit_of(e.creator_id),
        )

    creators = [
        *(from_pick(p, True) for p in tier1.picked),
        *(from_pick(p, False) for p in tier1.benched),
    ]
    total = offer_total(c.price_eur for c in creators if c.included)
    return Offer(
        id=0,
        source=source,
        brand=asking.brand,
        category=brief.category or (expansion.category if expansion else None) or "uncategorized",
        created_at=now,
        parsed_brief=brief,
        competitors=list(
            chips if chips is not None else (expansion.competitors if expansion else [])
        ),
        cooldown_days=asking.cooldown_days,
        tier1=OfferTier(creators=creators, slots=[], internal_assets=[], total_eur=total),
        tier2=OfferTier(
            creators=creators,
            slots=tier2.slots,
            internal_assets=tier2.internal_assets,
            total_eur=tier2.total_eur,
        ),
        excluded=[
            *(from_pick(p, False, in_tier1=False) for p in tier1.blocked),
            *(from_exclusion(x) for x in exclusions),
            *(from_refusal(x) for x in refusals),
            *(from_audience(x) for x in audience_exclusions),
        ],
        share_token="",
        source_campaign_id=source_campaign_id,
        selection_note=tier1.note,
    )


# --- The graph ---------------------------------------------------------------------------

STEPS = (
    "parse_brief",
    "expand_competitors",
    "match_creators",
    "audit_exposures",
    "query_vault",
    "select_tiers",
    "generate_concepts",
    "compute_pricing",
    "assemble_offer",
    "save_offer",
)


class InboundState(TypedDict):
    """The run's state. The run starts with `org_id`, `request`, `today`, `media_base`, `llm`,
    `cancelled`, `source`, `source_campaign_id` and `blocked`; each step adds its own."""

    org_id: int
    request: BriefRunRequest
    today: date
    media_base: str
    llm: ModelClient
    strong: ModelClient | None
    started: float
    brief: ParsedBrief
    expansion: CompetitorExpansion | None
    suggested: bool
    asking: AskingBrand
    match: MatchResult
    audits: dict[int, CreatorAudit]
    vault_slots: list[Slot]
    events: OwnedEvents
    tracks: list[InternalAsset]  # catalog tracks suited to the brief's category, best first
    tier1: Tier1Pick
    tier2: Tier2Pick
    concepts: dict[int, list[InVoiceConcept]]
    concept_notes: list[str]
    concepts_without_profile: int
    exclusions: list[PricedExclusion]
    audience_exclusions: list[PricedAudienceExclusion]
    pricing: BrandPricing
    price_cfg: PricingConfig  # the organization's pricing rules, read once per run
    refusals: list[PricedRefusal]
    offer: Offer
    offer_id: int
    indexed_ids: list[int]
    tone_fit_unavailable: bool
    brand_fit_unavailable: bool
    brand_fits: dict[int, BrandFit]  # creator id → the model's brand fit; {} when unavailable
    cancelled: threading.Event
    source: OfferSource  # "brief" unless the first step says otherwise
    source_campaign_id: int | None
    blocked: dict[int, Finding]  # creator id → forced hard_block finding (counter-campaign)
    # Lines the match reads beside the brief's objectives and the offer never shows (#159)
    match_context: NotRequired[list[str]]


def _budget(brief: ParsedBrief) -> float:
    if brief.budget_eur is None:
        raise ValueError("The brief needs a budget in euros")
    return brief.budget_eur


def _eur(amount: float) -> str:
    return f"€{amount:,.2f}"


# Each node opens its own connection: the parallel branches run in different threads.


def _parse_node(state: InboundState) -> Update:
    with closing(connect()) as conn:
        return {"brief": check_brief(conn, state["org_id"], state["request"].brief)}


def _parse_detail(state: InboundState, update: Update) -> str:
    brief: ParsedBrief = update["brief"]
    exclusions = ", ".join(brief.exclusions) or "none"
    category = brief.category or "no category"
    return f"{brief.brand} · {category} · budget {_eur(_budget(brief))} · exclusions: {exclusions}"


def _expand_node(state: InboundState) -> Update:
    brief = state["brief"]
    with closing(connect()) as conn:
        indexed_ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM creators WHERE org_id = ? AND median_views_10 IS NOT NULL"
                " ORDER BY id",
                (state["org_id"],),
            ).fetchall()
        ]
        chips = state["request"].competitors
        suggested = (
            chips is None
            and brief.brand is not None
            and find_sponsor(conn, state["org_id"], brief.brand) is None
        )
        expansion = expand_competitors(
            conn, state["org_id"], brief.brand, client=state["llm"], suggest=chips is None
        )
        asking = asking_brand(conn, state["org_id"], brief, expansion, state["request"].competitors)
    return {
        "expansion": expansion,
        "asking": asking,
        "indexed_ids": indexed_ids,
        "suggested": suggested,
    }


def _expand_detail(state: InboundState, update: Update) -> str:
    asking: AskingBrand = update["asking"]
    expansion: CompetitorExpansion | None = update["expansion"]
    chips = state["request"].competitors
    listed = chips if chips is not None else (expansion.competitors if expansion else [])
    suggested: bool = update["suggested"]
    source = "your chips" if chips is not None else "the model" if suggested else "the catalog"
    note = " · suggested by the model: not in the catalog" if suggested else ""
    if not listed:
        return f"No competitors for {asking.brand} from {source}{note}"
    return (
        f"{len(listed)} competitors from {source}: {', '.join(listed)}"
        f" · {asking.cooldown_days}-day cooldown{note}"
    )


def _open_transcripts() -> ChromaCollection | None:
    """The transcript chunks, or None when they cannot be read: affinity is then left out."""
    try:
        return transcripts_collection()
    except Exception as error:  # a broken vector store must not fail the run
        logger.warning("transcripts unavailable: %s: %s", type(error).__name__, error)
        return None


def _affinities(org_id: int, ids: Sequence[int], query: str) -> dict[int, float]:
    collection = _open_transcripts()
    out: dict[int, float] = {}
    for cid in ids:
        try:
            value = category_affinity(collection, org_id, cid, query)
        except Exception as error:  # e.g. the embedding model cannot load
            logger.warning("category affinity unavailable: %s: %s", type(error).__name__, error)
            return {}
        if value is not None:
            out[cid] = value
    return out


BRAND_FIT_BUDGET_S = 25.0
"""The longest the brand-fit call may take. It runs in the match step, before the concepts, so it
also stops `CONCEPTS_RESERVE_S` before the point where concepts' own budget would end: a slow
call leaves brand fit unknown for every creator and the run goes on."""
CONCEPTS_RESERVE_S = 15.0
"""What the run keeps for the steps after the match, concepts included."""


def _matching_brief(state: InboundState) -> ParsedBrief:
    """The brief as the match reads it: its objectives plus the run's matching-only context
    (a Radar build's brand and key-message lines). The offer keeps the brief as it was."""
    brief = state["brief"]
    context = state.get("match_context") or []
    if not context:
        return brief
    return brief.model_copy(update={"objectives": [*brief.objectives, *context]})


def _match_node(state: InboundState) -> Update:
    brief = _matching_brief(state)
    expansion = state["expansion"]
    category = brief.category or (expansion.category if expansion else None)
    ids = state["indexed_ids"]
    with closing(connect()) as conn:
        pricing = brand_pricing(conn, state["org_id"], brief.brand, category)
        summaries = tone_summaries(conn, state["org_id"], ids)
        tones = tone_fits(brief, summaries, client=state["llm"])
        # Brand fit judges the creators with a content profile: without one the model would
        # guess. The counter-campaign runs without a strong client: it scores without it.
        strong: ModelClient | None = state.get("strong")
        judged = {
            cid: x
            for cid, x in profile_inputs(conn, state["org_id"], ids).items()
            if x.content_profile
        }
        started: float = state.get("started") or time.monotonic()
        window = started + RUN_TIMEOUT_S - CONCEPTS_MARGIN_S - CONCEPTS_RESERVE_S
        fits = (
            brand_fits(
                brief,
                judged,
                client=strong,
                timeout_s=min(BRAND_FIT_BUDGET_S, window - time.monotonic()),
            )
            if strong is not None
            else None
        )
        return {
            "pricing": pricing,
            "price_cfg": org_pricing(conn, state["org_id"]),
            "match": match_creators(
                conn,
                state["org_id"],
                brief.exclusions,
                state["today"],
                ids,
                target_age_bands=brief.target_age_bands,
                target_countries=brief.target_countries,
                under18_limit=brief_under18_limit(conn, state["org_id"], brief),
                category=pricing.category,
                affinities=_affinities(state["org_id"], ids, brief_query(brief)),
                tone_fits=tones or {},
                brand_fits=fits or {},
            ),
            "tone_fit_unavailable": tones is None,
            "brand_fit_unavailable": fits is None,
            "brand_fits": fits or {},
        }


def _match_detail(state: InboundState, update: Update) -> str:
    match: MatchResult = update["match"]
    detail = (
        f"{len(match.candidates)} candidates · {len(match.excluded)} excluded by the brief"
        f" · {len(match.audience_excluded)} over the under-18 limit"
        f" · {len(match.not_indexed)} not indexed"
        + (f" · {len(match.refused)} refused the category" if match.refused else "")
    )
    if update["brand_fit_unavailable"]:
        detail += " · brand fit unavailable"
    return detail + (" · tone fit unavailable" if update["tone_fit_unavailable"] else "")


def _audit_node(state: InboundState) -> Update:
    """Every indexed creator of the org, from the snapshot `expand_competitors` took: it runs
    beside match, so it cannot wait for the candidate list."""
    with closing(connect()) as conn:
        audits = audit_exposures(
            conn,
            state["org_id"],
            state["indexed_ids"],
            state["asking"],
            state["today"],
            state["media_base"],
        )
    return {"audits": force_blocks(audits, state["blocked"])}


def _audit_detail(state: InboundState, update: Update) -> str:
    audits: dict[int, CreatorAudit] = update["audits"]
    hard = sum(a.severity == "hard_block" for a in audits.values())
    soft = sum(a.severity == "soft_warning" for a in audits.values())
    return f"{len(audits)} ledgers audited · {hard} hard blocks · {soft} soft warnings"


def _vault_node(state: InboundState) -> Update:
    """Published Vault slots in the offer's category or an adjacent one, the org's owned
    events from the database (#138) and its catalog tracks suited to the offer's own category
    (#141). Runs beside match and audit."""
    expansion = state["expansion"]
    asking = state["asking"]
    category = state["brief"].category or (expansion.category if expansion else None)
    with closing(connect()) as conn:
        slots = query_vault(
            conn,
            state["org_id"],
            category,
            expansion.adjacent_categories if expansion else [],
            asking,
            state["today"],
            state["media_base"],
        )
        assets = list_assets(conn, state["org_id"])
    return {
        "vault_slots": slots,
        "events": owned_events(assets, asking),
        "tracks": offered_tracks(assets, category, asking.exclusions),
    }


def _vault_detail(state: InboundState, update: Update) -> str:
    slots: list[Slot] = update["vault_slots"]
    events: OwnedEvents = update["events"]
    tracks: list[InternalAsset] = update["tracks"]
    detail = f"{len(slots)} Vault slots · {len(events.offered)} owned events"
    if events.left_out:
        detail += f" · {len(events.left_out)} left out: a competitor is a partner"
    if tracks:
        detail += f" · {len(tracks)} tracks"
    return detail


def _select_node(state: InboundState) -> Update:
    budget = _budget(state["brief"])
    cfg = state["price_cfg"]
    tier1 = select_tier1(
        state["match"].candidates,
        state["audits"],
        budget,
        cfg,
        brand=state["pricing"],
        wanted=state["brief"].creators_wanted,
    )
    tier2 = select_tier2(
        tier1.total_eur,
        state["vault_slots"],
        state["events"].offered,
        budget,
        cfg,
        tracks=state["tracks"],
    )
    return {"tier1": tier1, "tier2": tier2}


def _select_detail(state: InboundState, update: Update) -> str:
    tier1: Tier1Pick = update["tier1"]
    tier2: Tier2Pick = update["tier2"]
    tracks = sum(a.kind == "music_sync" for a in tier2.internal_assets)
    events = len(tier2.internal_assets) - tracks
    benched = {
        reason: sum(p.bench_reason == reason for p in tier1.benched)
        for reason in ("over_budget", "weak_fit", "not_needed")
    }
    return (
        f"{len(tier1.picked)} in Tier 1 · {benched['over_budget']} over budget"
        + (f" · {benched['weak_fit']} weak fits" if benched["weak_fit"] else "")
        + (f" · {benched['not_needed']} not needed" if benched["not_needed"] else "")
        + f" · {len(tier1.blocked)} hard-blocked"
        f" · Tier 2: {len(tier2.slots)} slots, {events} events"
        + (f", {tracks} tracks" if tracks else "")
        + (f" · {tier1.note}" if tier1.note else "")
    )


CONCEPTS_MARGIN_S = 10.0
"""What the run keeps after the concepts step for pricing, assembling and saving the offer."""


def _concepts_node(state: InboundState) -> Update:
    """Concepts for the included Tier 1 creators, beside pricing. Never fails the run: a
    creator whose call fails or is not back by the run's deadline gets none and a note."""
    brief = state["brief"]
    picked = [(p.candidate.creator_id, p.candidate.name) for p in state["tier1"].picked]
    strong: ModelClient | None = state.get("strong")
    started: float = state.get("started") or time.monotonic()
    budget = max(0.0, started + RUN_TIMEOUT_S - CONCEPTS_MARGIN_S - time.monotonic())
    concepts: dict[int, list[InVoiceConcept]] = {}
    notes: list[str] = []
    if strong is not None and not state["cancelled"].is_set():
        with closing(connect()) as conn:
            concepts, notes = generate_concepts(
                conn,
                state["org_id"],
                picked,
                brief.brand or "",
                brief,
                client=strong,
                cancelled=state["cancelled"],
                timeout_s=budget,
            )
    return {
        "concepts": concepts,
        "concept_notes": notes,
        "concepts_without_profile": sum(1 for cid, _ in picked if cid not in concepts),
    }


def _concepts_detail(state: InboundState, update: Update) -> str:
    concepts: dict[int, list[InVoiceConcept]] = update["concepts"]
    total = sum(len(c) for c in concepts.values())
    detail = f"{total} concepts for {len(state['tier1'].picked)} Tier 1 creators"
    without: int = update["concepts_without_profile"]
    if without:
        detail += f" · {without} without a voice profile"
    by_reason: dict[str, list[str]] = {}
    for note in update["concept_notes"]:
        name, _, reason = note.partition(": ")
        by_reason.setdefault(reason, []).append(name)
    for reason, names in by_reason.items():
        detail += f" · concepts unavailable: {reason} ({', '.join(names)})"
    return detail


def _price_node(state: InboundState) -> Update:
    with closing(connect()) as conn:
        brand, cfg = state["pricing"], state["price_cfg"]
        exclusions = price_excluded(
            conn, state["org_id"], state["match"].excluded, state["media_base"], cfg, brand=brand
        )
        audience_exclusions = price_audience_excluded(
            conn, state["org_id"], state["match"].audience_excluded, cfg, brand=brand
        )
    return {
        "exclusions": exclusions,
        "audience_exclusions": audience_exclusions,
        "refusals": price_refused(state["match"].refused, brand, cfg),
    }


def _price_detail(state: InboundState, update: Update) -> str:
    tier2 = state["tier2"]
    return (
        f"Tier 1 {_eur(state['tier1'].total_eur)} of {_eur(_budget(state['brief']))}"
        f" · Tier 2 {_eur(tier2.total_eur)} of {_eur(tier2.cap_eur)}"
    )


def _assemble_node(state: InboundState) -> Update:
    with closing(connect()) as conn:
        offer = assemble_offer(
            conn,
            state["org_id"],
            state["brief"],
            state["expansion"],
            state["asking"],
            state["tier1"],
            state["audits"],
            state["exclusions"],
            state["today"],
            datetime.now(UTC),
            chips=state["request"].competitors,
            audience_exclusions=state["audience_exclusions"],
            tier2=state["tier2"],
            concepts=state.get("concepts"),
            source=state["source"],
            source_campaign_id=state["source_campaign_id"],
            refusals=state["refusals"],
            brand_fits=state.get("brand_fits"),
        )
    return {"offer": offer}


def _assemble_detail(state: InboundState, update: Update) -> str:
    offer: Offer = update["offer"]
    rows = offer.tier1.creators
    included = sum(c.included for c in rows)
    benched = [
        f"{n} {label}"
        for reason, label in (
            ("over_budget", "over budget"),
            ("weak_fit", "weak fit"),
            ("not_needed", "not needed"),
        )
        if (n := sum(not c.included and c.bench_reason == reason for c in rows))
    ]
    return (
        f"{included} creator{'' if included == 1 else 's'} in Tier 1"
        + "".join(f" · {b}" for b in benched)
        + f" · {len(offer.excluded)} excluded · total {_eur(offer.tier1.total_eur)}"
    )


def _save_node(state: InboundState) -> Update:
    if state["cancelled"].is_set():
        raise RuntimeError("The run ended before the offer was saved")
    with closing(connect()) as conn:
        return {"offer_id": offers.save_offer(conn, state["org_id"], state["offer"]).id}


def _save_detail(state: InboundState, update: Update) -> str:
    return f"Offer {update['offer_id']} saved"


FirstStep = tuple[str, Callable[[InboundState], Update], Callable[[InboundState, Update], str]]
"""A run's first step: its name, its node and its detail. The node must return `brief`; it may
also set `request`, `source`, `source_campaign_id` and `blocked`."""


def build_inbound_graph(
    first: FirstStep | None = None, *, concepts: bool = True
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """first → expand_competitors → {match_creators, audit_exposures, query_vault} →
    select_tiers → {generate_concepts, compute_pricing} → assemble_offer → save_offer. `first`
    defaults to parse_brief; the counter-campaign swaps in its own and runs without
    `generate_concepts` (`concepts=False`: its contract has no such step). No checkpointer."""
    head, head_node, head_detail = first or ("parse_brief", _parse_node, _parse_detail)
    graph = StateGraph(InboundState)
    nodes = [
        step(head, head_node, head_detail),
        step("expand_competitors", _expand_node, _expand_detail),
        step("match_creators", _match_node, _match_detail),
        step("audit_exposures", _audit_node, _audit_detail),
        step("query_vault", _vault_node, _vault_detail),
        step("select_tiers", _select_node, _select_detail),
        step("generate_concepts", _concepts_node, _concepts_detail),
        step("compute_pricing", _price_node, _price_detail),
        step("assemble_offer", _assemble_node, _assemble_detail),
        step("save_offer", _save_node, _save_detail, result_id=lambda u: u["offer_id"]),
    ]
    for name, node in zip((head, *STEPS[1:]), nodes, strict=True):
        if name == "generate_concepts" and not concepts:
            continue
        graph.add_node(name, node)  # pyright: ignore[reportUnknownMemberType]
    graph.add_edge(START, head)
    graph.add_edge(head, "expand_competitors")
    graph.add_edge("expand_competitors", "match_creators")
    graph.add_edge("expand_competitors", "audit_exposures")
    graph.add_edge("expand_competitors", "query_vault")
    graph.add_edge(["match_creators", "audit_exposures", "query_vault"], "select_tiers")
    graph.add_edge("select_tiers", "compute_pricing")
    if concepts:
        graph.add_edge("select_tiers", "generate_concepts")
        graph.add_edge(["generate_concepts", "compute_pricing"], "assemble_offer")
    else:
        graph.add_edge("compute_pricing", "assemble_offer")
    graph.add_edge("assemble_offer", "save_offer")
    graph.add_edge("save_offer", END)
    return graph.compile()  # pyright: ignore[reportUnknownMemberType]


def run_inbound(
    org_id: int,
    request: BriefRunRequest,
    today: date,
    media_base: str,
    llm: ModelClient,
    *,
    strong: ModelClient,
) -> AsyncIterator[RunEvent]:
    """The run's events, one running/done pair per step; the last carries the offer id. `llm`
    (fast tier) suggests competitors for a brand outside the catalog and rates tone fit;
    `strong` judges brand fit and writes the in-voice concepts, within the run's deadline."""
    cancelled = threading.Event()
    state: dict[str, Any] = {
        "cancelled": cancelled,
        "org_id": org_id,
        "request": request,
        "today": today,
        "media_base": media_base,
        "llm": llm,
        "strong": strong,
        "started": time.monotonic(),
        "source": "brief",
        "source_campaign_id": None,
        "blocked": {},
    }
    return stream_events(build_inbound_graph(), state, cancelled)
