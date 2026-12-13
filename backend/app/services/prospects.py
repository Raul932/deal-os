"""Future Stars prospects: new Romanian creators that discovery found on TikTok, YouTube and
Influencers.club, not on the roster or the watchlist. A prospect is one person
(`star_prospects`); each source, seed and post that found them is one reason
(`star_prospect_reasons`)."""

import re
import sqlite3
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date
from typing import Literal

import httpx2

from app.config import FutureStarsConfig, FutureStarsInfluencersClub, load_pricing
from app.models.schemas import (
    Handles,
    Platform,
    Prospect,
    ProspectDiscovery,
    ProspectReason,
    ProspectSource,
    ProspectStatus,
)
from app.services.cache import CacheMissError
from app.services.detection import fold
from app.services.influencers_club import (
    IC_TIMEOUT_S,
    IcCreator,
    InfluencersClubError,
    fetch_page,
    is_cached,
)
from app.services.prospect_checks import load_check
from app.services.tiktok_apify import ApifyError, TikTokSeedPost, search_posts
from app.services.watchlist import (
    ID_FIELDS,
    identity,
    is_non_creator,
    row_identity,
    same_person,
)
from app.services.youtube import (
    ChannelStats,
    SearchHit,
    TrendingVideo,
    YouTubeClient,
    YouTubeError,
)

RecordOutcome = Literal["new", "seen_again", "known", "dismissed"]

RUN_DEADLINE_S = 120.0  # a discovery run returns after this, with a note for what is left
APIFY_CONCURRENCY = 3  # Apify actor runs at once

# Only these are Romanian on their own: Turkish and others use the cedilla forms, and
# ă, â, î are common in French and Vietnamese.
_COMMA_BELOW = frozenset("țȚșȘ")
_DIACRITICS = frozenset("ăâîșțşţĂÂÎȘȚŞŢ")
# Words common in Romanian and rare in other languages (not si, noi, voi, asta, frate:
# Italian, Spanish and French use them), matched without diacritics.
RO_WORDS = frozenset(
    {
        "sunt", "pentru", "acum", "foarte", "cand", "unde", "mersi", "aici", "ceva",
        "nimic", "doar", "vreau", "fratilor", "romania", "bucuresti",
    }
)  # fmt: skip


@dataclass(frozen=True)
class ProspectFound:
    """One sighting of a creator by a discovery source."""

    name: str
    platform: Platform
    source: ProspectSource
    subject: str  # the hashtag, the query, or "trending"
    evidence_url: str
    seen_on: date
    followers: int | None
    country: str | None
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None  # '@x'
    tiktok_handle: str | None = None  # '@x'
    avatar_url: str | None = None
    instagram_handle: str | None = None  # 'x', without the '@'
    growth_pct: float | None = None  # follower growth in percent over `growth_months`
    growth_months: int | None = None


def looks_romanian(text: str) -> bool:
    """ș or ț (comma below), or a word of `RO_WORDS` next to another Romanian letter, or at
    least 2 distinct words of `RO_WORDS`. A lone ă, â or î is not enough."""
    if any(c in _COMMA_BELOW for c in text):
        return True
    words = set(re.findall(r"\w+", fold(text)))
    hits = len(words & RO_WORDS)
    return hits >= (1 if any(c in _DIACRITICS for c in text) else 2)


def tiktok_found(
    posts: Sequence[TikTokSeedPost], source: ProspectSource, subject: str, day: date
) -> list[ProspectFound]:
    """Authors in region RO, or with no region and a Romanian caption."""
    result: list[ProspectFound] = []
    for item in posts:
        author = item.author
        romanian = author.region == "RO" or (
            author.region is None and looks_romanian(item.post.caption or "")
        )
        if not romanian:
            continue
        result.append(
            ProspectFound(
                name=author.nickname or author.handle,
                platform="tiktok",
                source=source,
                subject=subject,
                evidence_url=item.post.url,
                seen_on=day,
                followers=author.fans,
                country=author.region,
                tiktok_handle=f"@{author.handle}",
                avatar_url=author.avatar_url,
            )
        )
    return result


def youtube_found(
    hits: Sequence[SearchHit] | Sequence[TrendingVideo],
    stats: Mapping[str, ChannelStats],
    source: ProspectSource,
    subject: str,
    day: date,
) -> list[ProspectFound]:
    """Channels with country RO, or with no country and a Romanian video title, description or
    channel name."""
    result: list[ProspectFound] = []
    for hit in hits:
        channel = stats.get(hit.channel_id)
        country = channel.country if channel else None
        if isinstance(hit, SearchHit):
            text, name = f"{hit.title} {hit.description}", hit.channel_title
        else:
            text, name = f"{hit.title} {hit.description} {hit.channel_title}", hit.channel_title
        romanian = country == "RO" or (country is None and looks_romanian(text))
        if not romanian:
            continue
        result.append(
            ProspectFound(
                name=(channel.title if channel and channel.title else name),
                platform="youtube",
                source=source,
                subject=subject,
                evidence_url=hit.url,
                seen_on=day,
                followers=channel.subscribers if channel else None,
                country=country,
                youtube_channel_id=hit.channel_id,
                youtube_handle=channel.handle if channel else None,
                avatar_url=channel.avatar_url if channel else None,
            )
        )
    return result


def _bare(handle: str | None) -> str | None:
    text = (handle or "").strip().lstrip("@").strip()
    return text or None


def profile_url(platform: Platform, handles: Mapping[str, str | None]) -> str | None:
    """The profile on `platform`, else on another platform the handles name; None without a
    handle or id. The backend twin of the frontend `profileUrl`."""
    tiktok = _bare(handles.get("tiktok_handle"))
    youtube = _bare(handles.get("youtube_handle"))
    channel = _bare(handles.get("youtube_channel_id"))
    instagram = _bare(handles.get("instagram_handle"))
    urls = {
        "tiktok": f"https://www.tiktok.com/@{tiktok}" if tiktok else None,
        "youtube": (
            f"https://www.youtube.com/@{youtube}"
            if youtube
            else f"https://www.youtube.com/channel/{channel}"
            if channel
            else None
        ),
        "instagram": f"https://www.instagram.com/{instagram}/" if instagram else None,
    }
    if urls.get(platform):
        return urls[platform]
    return next((url for url in urls.values() if url), None)


def _short_count(n: int) -> str:
    for size, suffix in ((1_000_000, "M"), (1_000, "k")):
        if n >= size:
            return f"{n / size:g}{suffix}"
    return str(n)


def ic_subject(cfg: FutureStarsInfluencersClub) -> str:
    """The reason subject of every Influencers.club hit, stable across runs:
    "Romania, 1k-100k, fastest growing"."""
    low, high = _short_count(cfg.followers_min), _short_count(cfg.followers_max)
    return f"{cfg.location}, {low}-{high}, fastest growing"


def ic_found(
    creators: Sequence[IcCreator], cfg: FutureStarsInfluencersClub, day: date
) -> list[ProspectFound]:
    """Every hit is Romanian (the search filters on the location). TikTok and YouTube handles
    get an '@'; the Instagram handle is stored without one, as the watchlist stores it."""
    subject = ic_subject(cfg)
    result: list[ProspectFound] = []
    for creator in creators:
        handles: dict[str, str | None] = {
            "tiktok_handle": f"@{creator.username}" if creator.platform == "tiktok" else None,
            "youtube_handle": f"@{creator.username}" if creator.platform == "youtube" else None,
            "youtube_channel_id": creator.channel_id if creator.platform == "youtube" else None,
            "instagram_handle": creator.username if creator.platform == "instagram" else None,
        }
        url = profile_url(creator.platform, handles)
        if url is None:
            continue
        result.append(
            ProspectFound(
                name=(creator.full_name or "").strip() or creator.username,
                platform=creator.platform,
                source="influencers_club",
                subject=subject,
                evidence_url=url,
                seen_on=day,
                followers=creator.followers,
                country="RO",
                youtube_channel_id=handles["youtube_channel_id"],
                youtube_handle=handles["youtube_handle"],
                tiktok_handle=handles["tiktok_handle"],
                avatar_url=creator.picture,
                instagram_handle=handles["instagram_handle"],
                growth_pct=creator.growth_pct,
                growth_months=cfg.growth_months,
            )
        )
    return result


def _found_values(found: ProspectFound) -> dict[str, str | None]:
    return {
        "youtube_channel_id": found.youtube_channel_id,
        "youtube_handle": found.youtube_handle,
        "tiktok_handle": found.tiktok_handle,
        "instagram_handle": found.instagram_handle,
    }


def _tracked_rows(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    """The org's roster creators and watchlist candidates."""
    columns = ", ".join(("name", *ID_FIELDS))
    return [
        row
        for table in ("creators", "watch_candidates")
        for row in conn.execute(f"SELECT {columns} FROM {table} WHERE org_id = ?", (org_id,))
    ]


def _is_known(conn: sqlite3.Connection, org_id: int, found: ProspectFound) -> bool:
    """A non-creator name, or the same person as any creator or watchlist candidate of the org."""
    if is_non_creator(conn, org_id, found.name):
        return True
    who = identity(found.name, _found_values(found))
    return any(same_person(row_identity(t), who) for t in _tracked_rows(conn, org_id))


def _add_reason(conn: sqlite3.Connection, prospect_id: int, found: ProspectFound) -> None:
    """One reason per (prospect, source, subject), so ranking follows how many seeds found a
    person, not how many posts. The newest sighting's link and date win."""
    seen = found.seen_on.isoformat()
    row = conn.execute(
        "SELECT id, seen_on FROM star_prospect_reasons"
        " WHERE prospect_id = ? AND source = ? AND subject = ? ORDER BY seen_on DESC, id DESC",
        (prospect_id, found.source, found.subject),
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO star_prospect_reasons (prospect_id, source, subject, evidence_url,"
            " seen_on) VALUES (?, ?, ?, ?, ?)",
            (prospect_id, found.source, found.subject, found.evidence_url, seen),
        )
    elif seen >= row["seen_on"]:
        conn.execute(
            "UPDATE star_prospect_reasons SET evidence_url = ?, seen_on = ? WHERE id = ?",
            (found.evidence_url, seen, row["id"]),
        )


def record_prospect(conn: sqlite3.Connection, org_id: int, found: ProspectFound) -> RecordOutcome:
    """`known` (roster, watchlist or non-creator: nothing written), `dismissed` (nothing
    written), `seen_again` (the prospect refreshed and the reason added) or `new`."""
    return _record(conn, org_id, found)[0]


def _record(
    conn: sqlite3.Connection, org_id: int, found: ProspectFound
) -> tuple[RecordOutcome, int | None]:
    """`record_prospect` plus the prospect id (None for `known`). The read and the write run in
    one `BEGIN IMMEDIATE` transaction, so two runs at once cannot both insert the same person."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        outcome = _record_locked(conn, org_id, found)
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
    return outcome


def _record_locked(
    conn: sqlite3.Connection, org_id: int, found: ProspectFound
) -> tuple[RecordOutcome, int | None]:
    if _is_known(conn, org_id, found):
        return "known", None
    who = identity(found.name, _found_values(found))
    rows = conn.execute("SELECT * FROM star_prospects WHERE org_id = ?", (org_id,)).fetchall()
    match = next((r for r in rows if same_person(row_identity(r), who)), None)
    if match is not None:
        if match["status"] == "dismissed":
            return "dismissed", int(match["id"])
        values = _found_values(found)
        # followers and growth are those of the prospect's own platform: a figure from another
        # platform never replaces them, so the numbers do not flip between runs and growth
        # never sits next to another platform's follower count.
        own = found.platform == match["platform"]
        followers = found.followers if own else None
        growth = found.growth_pct if own else None
        months = found.growth_months if growth is not None else None
        conn.execute(
            "UPDATE star_prospects SET"
            " followers = COALESCE(?, followers), country = COALESCE(country, ?),"
            " avatar_url = COALESCE(?, avatar_url),"
            " youtube_channel_id = COALESCE(youtube_channel_id, ?),"
            " youtube_handle = COALESCE(youtube_handle, ?),"
            " tiktok_handle = COALESCE(tiktok_handle, ?),"
            " instagram_handle = COALESCE(instagram_handle, ?),"
            " growth_pct = COALESCE(?, growth_pct), growth_months = COALESCE(?, growth_months),"
            " last_seen = MAX(last_seen, ?) WHERE id = ?",
            (
                followers,
                found.country,
                found.avatar_url,
                values["youtube_channel_id"],
                values["youtube_handle"],
                values["tiktok_handle"],
                values["instagram_handle"],
                growth,
                months,
                found.seen_on.isoformat(),
                match["id"],
            ),
        )
        _add_reason(conn, int(match["id"]), found)
        return "seen_again", int(match["id"])
    cur = conn.execute(
        "INSERT INTO star_prospects (org_id, name, platform, youtube_channel_id, youtube_handle,"
        " tiktok_handle, instagram_handle, avatar_url, followers, country, first_seen,"
        " last_seen, growth_pct, growth_months)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            found.name,
            found.platform,
            found.youtube_channel_id,
            found.youtube_handle,
            found.tiktok_handle,
            found.instagram_handle,
            found.avatar_url,
            found.followers,
            found.country,
            found.seen_on.isoformat(),
            found.seen_on.isoformat(),
            found.growth_pct,
            found.growth_months if found.growth_pct is not None else None,
        ),
    )
    assert cur.lastrowid is not None
    _add_reason(conn, cur.lastrowid, found)
    return "new", cur.lastrowid


def _prospect(conn: sqlite3.Connection, row: sqlite3.Row, cfg: FutureStarsConfig) -> Prospect:
    reasons = conn.execute(
        "SELECT source, subject, evidence_url, seen_on FROM star_prospect_reasons"
        " WHERE prospect_id = ? ORDER BY seen_on DESC, id DESC",
        (row["id"],),
    ).fetchall()
    return Prospect(
        id=row["id"],
        name=row["name"],
        platform=row["platform"],
        handles=Handles(**{f: row[f] for f in ID_FIELDS}),
        avatar_url=row["avatar_url"],
        followers=row["followers"],
        country=row["country"],
        romanian_by="country" if row["country"] else "language",
        status=row["status"],
        note=row["note"],
        first_seen=date.fromisoformat(row["first_seen"]),
        last_seen=date.fromisoformat(row["last_seen"]),
        growth_pct=row["growth_pct"],
        growth_months=row["growth_months"],
        check=load_check(conn, row["id"], row["followers"], cfg.profile_check),
        reasons=[
            ProspectReason(
                source=r["source"],
                subject=r["subject"],
                evidence_url=r["evidence_url"],
                seen_on=date.fromisoformat(r["seen_on"]),
            )
            for r in reasons
        ],
    )


_LIST_SQL = (
    "SELECT p.*, (SELECT COUNT(*) FROM star_prospect_reasons r WHERE r.prospect_id = p.id) AS n"
    " FROM star_prospects p WHERE p.org_id = ?"
)
# Ties go to the fastest growth (Influencers.club), then the newest row.
_ORDER = " ORDER BY n DESC, p.last_seen DESC, p.growth_pct DESC NULLS LAST, p.id DESC"


def list_prospects(
    conn: sqlite3.Connection,
    org_id: int,
    status: ProspectStatus | None = None,
    cfg: FutureStarsConfig | None = None,
) -> list[Prospect]:
    """Most reasons first, then the newest sighting, then the fastest growth. A prospect who has
    since joined the roster or the watchlist is left out. Each carries the verdict on its
    profile check, with the thresholds of `cfg` (pricing.yaml by default)."""
    cfg = cfg or load_pricing().future_stars
    if status is None:
        rows = conn.execute(_LIST_SQL + _ORDER, (org_id,)).fetchall()
    else:
        rows = conn.execute(_LIST_SQL + " AND p.status = ?" + _ORDER, (org_id, status)).fetchall()
    tracked = [row_identity(r) for r in _tracked_rows(conn, org_id)]
    return [
        _prospect(conn, row, cfg)
        for row in rows
        if not any(same_person(row_identity(row), who) for who in tracked)
    ]


def set_status(
    conn: sqlite3.Connection,
    org_id: int,
    prospect_id: int,
    status: ProspectStatus,
    note: str | None = None,
) -> Prospect | None:
    """None when the org has no such prospect. A `note` of None keeps the current note."""
    cur = conn.execute(
        "UPDATE star_prospects SET status = ?, note = COALESCE(?, note)"
        " WHERE id = ? AND org_id = ?",
        (status, note, prospect_id, org_id),
    )
    conn.commit()
    if cur.rowcount == 0:
        return None
    row = conn.execute("SELECT * FROM star_prospects WHERE id = ?", (prospect_id,)).fetchone()
    return _prospect(conn, row, load_pricing().future_stars)


# --- The discovery run -------------------------------------------------------------------


class _Tally:
    """Counts people, not posts: a person found in several posts of a run counts once."""

    def __init__(self) -> None:
        self.new_ids: set[int] = set()
        self.seen_ids: set[int] = set()
        self.known_keys: set[str] = set()

    @property
    def new(self) -> int:
        return len(self.new_ids)

    @property
    def seen_again(self) -> int:
        return len(self.seen_ids - self.new_ids)

    @property
    def known(self) -> int:
        return len(self.known_keys)

    def record(self, conn: sqlite3.Connection, org_id: int, items: Sequence[ProspectFound]) -> None:
        for item in items:
            outcome, prospect_id = _record(conn, org_id, item)
            if prospect_id is None:
                self.known_keys.add(
                    item.youtube_channel_id
                    or (item.tiktok_handle or "").lower()
                    or (item.youtube_handle or "").lower()
                    or (item.instagram_handle or "").lower()
                    or item.name
                )
            elif outcome == "new":
                self.new_ids.add(prospect_id)
            elif outcome == "seen_again":
                self.seen_ids.add(prospect_id)


def _tiktok(
    conn: sqlite3.Connection,
    org_id: int,
    token: str | None,
    http: httpx2.Client | None,
    today: date,
    cfg: FutureStarsConfig,
    tally: _Tally,
    notes: list[str],
    deadline: float,
) -> None:
    """The seeds run `APIFY_CONCURRENCY` at a time. A seed still running at the deadline is
    noted and left to finish in the background: its answer is cached for the next run."""
    if not token:
        notes.append("APIFY_TOKEN is not set: TikTok search skipped")
        return
    runs: tuple[tuple[Literal["hashtag", "query"], ProspectSource, list[str]], ...] = (
        ("hashtag", "tiktok_hashtag", cfg.seeds.tiktok_hashtags),
        ("query", "tiktok_search", cfg.seeds.tiktok_queries),
    )
    pool = ThreadPoolExecutor(max_workers=APIFY_CONCURRENCY)
    try:
        jobs: list[tuple[ProspectSource, str, Future[list[TikTokSeedPost]]]] = [
            (
                source,
                seed,
                pool.submit(
                    search_posts,
                    kind,
                    seed,
                    today,
                    cfg.discovery.tiktok_results_per_seed,
                    token,
                    http,
                ),
            )
            for kind, source, seeds in runs
            for seed in seeds
        ]
        for source, seed, job in jobs:
            try:
                posts = job.result(timeout=max(0.0, deadline - time.monotonic()))
            except FutureTimeout:
                notes.append(
                    f"{source} '{seed}' not finished within the run limit: run discovery again"
                )
                continue
            except (ApifyError, CacheMissError) as error:
                notes.append(f"{source} '{seed}' skipped: {error}")
                continue
            tally.record(conn, org_id, tiktok_found(posts, source, seed, today))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _youtube(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: YouTubeClient | None,
    today: date,
    cfg: FutureStarsConfig,
    tally: _Tally,
    notes: list[str],
    deadline: float,
) -> None:
    if youtube is None:
        notes.append("YOUTUBE_API_KEY is not set: YouTube search and trending skipped")
        return
    limit = cfg.discovery.youtube_max_searches
    queries = cfg.seeds.youtube_queries
    if len(queries) > limit:
        notes.append(
            f"YouTube search: {len(queries) - limit} queries past the limit of {limit} skipped"
        )
    for query in queries[:limit]:
        if time.monotonic() >= deadline:
            notes.append(f"youtube_search '{query}' not run: run limit reached")
            continue
        try:
            hits = youtube.search_recent(
                query,
                today,
                cfg.discovery.youtube_published_days,
                cfg.discovery.youtube_results_per_query,
            )
            stats = youtube.channel_stats([h.channel_id for h in hits], today)
        except (YouTubeError, CacheMissError) as error:
            notes.append(f"youtube_search '{query}' skipped: {error}")
            continue
        tally.record(conn, org_id, youtube_found(hits, stats, "youtube_search", query, today))
    if time.monotonic() >= deadline:
        notes.append("youtube_trending 'trending' not run: run limit reached")
        return
    try:
        videos = youtube.trending(today, "RO", cfg.discovery.trending_results)
        stats = youtube.channel_stats([v.channel_id for v in videos], today)
    except (YouTubeError, CacheMissError) as error:
        notes.append(f"youtube_trending 'trending' skipped: {error}")
        return
    tally.record(conn, org_id, youtube_found(videos, stats, "youtube_trending", "trending", today))


def _credits(value: float) -> str:
    return f"{round(value, 2):g}"


def _influencers_club(
    conn: sqlite3.Connection,
    org_id: int,
    key: str | None,
    http: httpx2.Client | None,
    today: date,
    cfg: FutureStarsConfig,
    tally: _Tally,
    notes: list[str],
    deadline: float,
) -> None:
    """Pages round-robin: page 0 of each platform, then page 1 of each, and so on. A platform
    stops at `max_creators_per_platform`, on a short page, at `total`, or on an error (noted).
    An uncached page is not fetched when it would take the credits below `credit_floor`; a
    cached page costs nothing and is always read. Bound by the run deadline: an uncached page is not
    fetched after it (a note names the platforms left), and each call times out after
    min(`IC_TIMEOUT_S`, the time left)."""
    if not key:
        notes.append("INFLUENCERS_CLUB_API_KEY is not set: Influencers.club skipped")
        return
    ic = cfg.influencers_club
    page_cost = ic.page_size * ic.credit_per_creator
    # The lowest figure seen is the newest: credits only go down.
    credits: float | None = None
    floor_hit = False
    late: list[str] = []
    active: list[Platform] = list(dict.fromkeys(ic.platforms))
    page = 0
    while active:
        for platform in list(active):
            if (
                credits is not None
                and credits - page_cost < ic.credit_floor
                and not is_cached(platform, ic, page)
            ):
                floor_hit = True
                active.remove(platform)
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0 and not is_cached(platform, ic, page):
                late.append(platform)
                active.remove(platform)
                continue
            try:
                result = fetch_page(
                    platform, ic, page, key, http, timeout_s=max(0.1, min(IC_TIMEOUT_S, remaining))
                )
            except (InfluencersClubError, CacheMissError) as error:
                notes.append(f"influencers_club '{platform}' skipped: {error}")
                active.remove(platform)
                continue
            if result.credits_left is not None:
                left = result.credits_left
                credits = left if credits is None else min(credits, left)
            tally.record(conn, org_id, ic_found(result.creators, ic, today))
            read = (page + 1) * ic.page_size
            if (
                len(result.creators) < ic.page_size
                or read >= ic.max_creators_per_platform
                or (result.total is not None and read >= result.total)
            ):
                active.remove(platform)
        page += 1
    if late:
        notes.append(f"Influencers.club {', '.join(late)} not run: run limit reached")
    if floor_hit and credits is not None:
        notes.append(
            f"Influencers.club: stopped at the credit floor ({_credits(credits)} credits left)"
        )
    if credits is not None:
        notes.append(f"Influencers.club: {_credits(credits)} credits left")


def discover_prospects(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: YouTubeClient | None,
    tiktok_token: str | None,
    http: httpx2.Client | None,
    today: date,
    cfg: FutureStarsConfig | None = None,
    deadline_s: float = RUN_DEADLINE_S,
    ic_key: str | None = None,
) -> ProspectDiscovery:
    """TikTok hashtags, TikTok queries (concurrently), YouTube searches (at most
    `youtube_max_searches`), YouTube trending, then Influencers.club. A seed that fails is
    skipped with a note; the run goes on. After `deadline_s` seconds TikTok and YouTube stop,
    with a note for each search not done. Influencers.club stops at the same deadline: a cached
    page costs nothing and is still read, an uncached one is not fetched after it."""
    cfg = cfg or load_pricing().future_stars
    deadline = time.monotonic() + deadline_s
    tally = _Tally()
    notes: list[str] = []
    _tiktok(conn, org_id, tiktok_token, http, today, cfg, tally, notes, deadline)
    _youtube(conn, org_id, youtube, today, cfg, tally, notes, deadline)
    _influencers_club(conn, org_id, ic_key, http, today, cfg, tally, notes, deadline)
    return ProspectDiscovery(
        new_prospects=tally.new,
        seen_again=tally.seen_again,
        skipped_known=tally.known,
        notes=notes,
        prospects=[p for p in list_prospects(conn, org_id) if p.status != "dismissed"],
    )
