"""#199: an analyzed ad becomes Radar opportunities.

The post goes into the ledger the way ingestion puts posts there: the poster becomes a
watchlist creator, the post a content item, each advertised brand a `paid_ad` row. Radar's own
steps then make the campaigns a scan would make from those rows (only the ones holding this
post) and save them without touching the rest of the feed. The next full scan finds the same
rows and keeps the same ids."""

import sqlite3
from collections.abc import Sequence
from datetime import date

from app.graphs.radar import (
    cluster_campaigns,
    describe_campaign,
    load_paid_posts,
    score_opportunities,
    summarize_campaign,
    summary_source,
)
from app.models.schemas import AdBrand, AdVerdict, CreatorCreate, Opportunity
from app.services.cache import CacheMissError
from app.services.content import upsert_content_items
from app.services.creator_pricing import org_pricing
from app.services.creators import local_day
from app.services.detection import UNKNOWN_CATEGORY
from app.services.llm import LlmError, ModelClient
from app.services.orgs import add_creator, find_sponsor, normalize_handle
from app.services.radar import CampaignDraft, list_opportunities, save_campaigns
from app.services.url_analysis import Poster, load_analysis, load_poster
from app.services.watchlist import Found, handle_key, record_found

DETECTOR = "analyzer_ad"
PLATFORM_NAME = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}

_LEDGER_SQL = """
INSERT INTO brand_exposures (creator_id, content_item_id, brand, category, exposure_type,
    timestamp_sec, evidence_url, matched_text, confidence, posted_at, detector, in_catalog)
VALUES (?, ?, ?, ?, 'paid_ad', ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET
    category = excluded.category,
    timestamp_sec = excluded.timestamp_sec,
    evidence_url = excluded.evidence_url,
    matched_text = excluded.matched_text,
    confidence = excluded.confidence,
    posted_at = excluded.posted_at,
    in_catalog = excluded.in_catalog
"""


class Refused(Exception):
    """The analysis cannot become opportunities; the message says why (a 409)."""


def turn_into_opportunities(
    conn: sqlite3.Connection, org_id: int, analysis_id: int, today: date, llm: ModelClient
) -> list[Opportunity]:
    """The opportunities of the campaigns that hold the analyzed post, best score first.
    Raises `LookupError` for an analysis that is not the org's and `Refused` (writing
    nothing) when the post cannot be a Radar campaign. A second call returns the same ids."""
    owner = conn.execute("SELECT org_id FROM url_analyses WHERE id = ?", (analysis_id,)).fetchone()
    analysis = load_analysis(conn, analysis_id)
    if owner is None or owner["org_id"] != org_id or analysis is None:
        raise LookupError(f"Analysis {analysis_id} not found")
    cfg = org_pricing(conn, org_id)
    if analysis.on_roster:
        raise Refused("This post is by a roster creator: it is our own deal, not a lead")
    ad = analysis.ad
    if ad is None or ad.verdict == "not_ad" or not ad.brands:
        raise Refused("The ad check found no ad in this post")
    poster = load_poster(conn, analysis_id)
    if poster is None:
        raise Refused("Analyze the link again: this analysis did not record who posted it")
    if not poster.post.posted_at:
        raise Refused("The post has no date, so Radar cannot place it in a campaign")
    day = local_day(poster.post.posted_at)
    if not 0 <= (today - day).days <= cfg.campaign_window_days:
        raise Refused(
            f"The post is from {day}, outside Radar's {cfg.campaign_window_days}-day"
            " campaign window"
        )
    creator_id = _creator(conn, org_id, poster)
    item_id = _ledger(conn, org_id, creator_id, poster, ad)
    _watch_reason(conn, org_id, creator_id, poster, ad.brands, day)
    clusters = [
        c
        for c in cluster_campaigns(load_paid_posts(conn, org_id, cfg), today, cfg)
        if any(p.content_item_id == item_id for p in c.posts)
    ]
    drafts = [describe_campaign(conn, org_id, c, cfg) for c in clusters]
    for draft in drafts:
        _summarize(conn, draft, llm)
    paid = load_paid_posts(conn, org_id, cfg)
    found = score_opportunities(conn, org_id, drafts, paid, today, cfg)
    ids = set(save_campaigns(conn, org_id, drafts, found))
    return [o for o in list_opportunities(conn, org_id) if o.campaign_id in ids]


def _creator(conn: sqlite3.Connection, org_id: int, poster: Poster) -> int:
    """The org's creator who owns the channel or handle, else a new watchlist creator. A roster
    owner is refused before anything is written."""
    want_handle = handle_key(poster.handle)
    for row in conn.execute(
        "SELECT id, is_roster, youtube_channel_id, tiktok_handle FROM creators"
        " WHERE org_id = ? ORDER BY id",
        (org_id,),
    ):
        same_channel = poster.channel_id and row["youtube_channel_id"] == poster.channel_id
        same_handle = want_handle and handle_key(row["tiktok_handle"]) == want_handle
        if same_channel or same_handle:
            if row["is_roster"]:
                raise Refused("This channel belongs to a roster creator: analyze the link again")
            return row["id"]
    # Only a free display name: `add_creator` would update the row that owns a taken one.
    base = poster.name.strip()
    name = base
    suffix = f"{base} · {PLATFORM_NAME[poster.post.platform]}"
    attempt = 0
    while conn.execute(
        "SELECT 1 FROM creators WHERE org_id = ? AND name = ?", (org_id, name)
    ).fetchone():
        attempt += 1
        name = suffix if attempt == 1 else f"{suffix} {attempt}"
    creator, _ = add_creator(conn, org_id, CreatorCreate(name=name))
    conn.execute(
        "UPDATE creators SET is_roster = 0, youtube_channel_id = ?, tiktok_handle = ? WHERE id = ?",
        (
            poster.channel_id,
            normalize_handle(poster.handle, "tiktok") if poster.handle else None,
            creator.id,
        ),
    )
    conn.commit()
    return creator.id


def _evidence(post_url: str, brand: AdBrand) -> tuple[int | None, str, str]:
    """The first spoken second (else None), the evidence URL and the first quote."""
    spoken = next((e for e in brand.evidence if e.source == "speech"), None)
    second = spoken.timestamp_sec if spoken and spoken.timestamp_sec is not None else None
    url = post_url if second is None else f"{post_url}{'&' if '?' in post_url else '?'}t={second}s"
    quote = brand.evidence[0].quote if brand.evidence else brand.brand
    return second, url, quote


def _ledger(
    conn: sqlite3.Connection, org_id: int, creator_id: int, poster: Poster, ad: AdVerdict
) -> int:
    """Stores the post and one `paid_ad` row per advertised brand; returns the content item."""
    post = poster.post
    upsert_content_items(conn, creator_id, [post])
    item = conn.execute(
        "SELECT id, posted_at FROM content_items"
        " WHERE creator_id = ? AND platform = ? AND external_id = ?",
        (creator_id, post.platform, post.external_id),
    ).fetchone()
    confidence = 0.9 if ad.verdict == "ad" else 0.6
    for brand in ad.brands:
        sponsor = find_sponsor(conn, org_id, brand.brand)
        second, url, quote = _evidence(post.url, brand)
        conn.execute(
            _LEDGER_SQL,
            (
                creator_id,
                item["id"],
                sponsor.brand if sponsor else brand.brand,
                sponsor.category if sponsor else UNKNOWN_CATEGORY,
                second,
                url,
                quote,
                confidence,
                item["posted_at"],
                DETECTOR,
                int(sponsor is not None),
            ),
        )
    conn.commit()
    return item["id"]


def _watch_reason(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    poster: Poster,
    brands: Sequence[AdBrand],
    day: date,
) -> None:
    names = ", ".join(b.brand for b in brands)
    record_found(
        conn,
        org_id,
        Found(
            name=poster.name,
            platform=poster.post.platform,
            source="paid_post",
            subject=poster.post.url,
            text=f"Ad for {names} found by the URL analyzer",
            evidence_url=poster.post.url,
            seen_on=day,
            youtube_channel_id=poster.channel_id,
            tiktok_handle=normalize_handle(poster.handle, "tiktok") if poster.handle else None,
        ),
        day,
        for_creator=creator_id,
    )


def _summarize(conn: sqlite3.Connection, draft: CampaignDraft, llm: ModelClient) -> None:
    """The campaign's angle and key messages; a model that is down or a demo cache miss leaves
    them empty."""
    try:
        summary = summarize_campaign(summary_source(conn, draft), draft.brand, llm)
    except (LlmError, CacheMissError):
        return
    draft.angle_summary = summary.angle
    draft.key_messages = summary.key_messages
