"""Future Stars prospects: new Romanian creators that discovery found on TikTok and YouTube,
not on the roster or the watchlist. A prospect is one person (`star_prospects`); each source,
seed and post that found them is one reason (`star_prospect_reasons`)."""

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

from app.config import FutureStarsConfig, load_pricing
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


def _found_values(found: ProspectFound) -> dict[str, str | None]:
    return {
        "youtube_channel_id": found.youtube_channel_id,
        "youtube_handle": found.youtube_handle,
        "tiktok_handle": found.tiktok_handle,
        "instagram_handle": None,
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
        # followers are those of the prospect's own platform: a count from another platform
        # never replaces it, so the number does not flip between runs.
        followers = found.followers if found.platform == match["platform"] else None
        conn.execute(
            "UPDATE star_prospects SET"
            " followers = COALESCE(?, followers), country = COALESCE(country, ?),"
            " avatar_url = COALESCE(?, avatar_url),"
            " youtube_channel_id = COALESCE(youtube_channel_id, ?),"
            " youtube_handle = COALESCE(youtube_handle, ?),"
            " tiktok_handle = COALESCE(tiktok_handle, ?),"
            " last_seen = MAX(last_seen, ?) WHERE id = ?",
            (
                followers,
                found.country,
                found.avatar_url,
                values["youtube_channel_id"],
                values["youtube_handle"],
                values["tiktok_handle"],
                found.seen_on.isoformat(),
                match["id"],
            ),
        )
        _add_reason(conn, int(match["id"]), found)
        return "seen_again", int(match["id"])
    cur = conn.execute(
        "INSERT INTO star_prospects (org_id, name, platform, youtube_channel_id, youtube_handle,"
        " tiktok_handle, avatar_url, followers, country, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            found.name,
            found.platform,
            found.youtube_channel_id,
            found.youtube_handle,
            found.tiktok_handle,
            found.avatar_url,
            found.followers,
            found.country,
            found.seen_on.isoformat(),
            found.seen_on.isoformat(),
        ),
    )
    assert cur.lastrowid is not None
    _add_reason(conn, cur.lastrowid, found)
    return "new", cur.lastrowid


def _prospect(conn: sqlite3.Connection, row: sqlite3.Row) -> Prospect:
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
_ORDER = " ORDER BY n DESC, p.last_seen DESC, p.id DESC"


def list_prospects(
    conn: sqlite3.Connection, org_id: int, status: ProspectStatus | None = None
) -> list[Prospect]:
    """Most reasons first, then the newest sighting. A prospect who has since joined the roster
    or the watchlist is left out."""
    if status is None:
        rows = conn.execute(_LIST_SQL + _ORDER, (org_id,)).fetchall()
    else:
        rows = conn.execute(_LIST_SQL + " AND p.status = ?" + _ORDER, (org_id, status)).fetchall()
    tracked = [row_identity(r) for r in _tracked_rows(conn, org_id)]
    return [
        _prospect(conn, row)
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
    return _prospect(conn, row)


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
                    item.youtube_channel_id or (item.tiktok_handle or "").lower() or item.name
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


def discover_prospects(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: YouTubeClient | None,
    tiktok_token: str | None,
    http: httpx2.Client | None,
    today: date,
    cfg: FutureStarsConfig | None = None,
    deadline_s: float = RUN_DEADLINE_S,
) -> ProspectDiscovery:
    """TikTok hashtags, TikTok queries (concurrently), YouTube searches (at most
    `youtube_max_searches`), then YouTube trending. A seed that fails is skipped with a note;
    the run goes on. After `deadline_s` seconds the run returns what it has, with a note for
    each search not done."""
    cfg = cfg or load_pricing().future_stars
    deadline = time.monotonic() + deadline_s
    tally = _Tally()
    notes: list[str] = []
    _tiktok(conn, org_id, tiktok_token, http, today, cfg, tally, notes, deadline)
    _youtube(conn, org_id, youtube, today, cfg, tally, notes, deadline)
    return ProspectDiscovery(
        new_prospects=tally.new,
        seen_again=tally.seen_again,
        skipped_known=tally.known,
        notes=notes,
        prospects=[p for p in list_prospects(conn, org_id) if p.status != "dismissed"],
    )
