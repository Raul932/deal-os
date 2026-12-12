"""The watchlist: outside creators found by a source with a reason and an evidence link,
ranked strongest first, promoted into `is_roster=false` creators and indexed.

A candidate is one person (`watch_candidates`); each source and subject that found them is one
reason (`watch_reasons`: one per trending chart, one per catalog brand they posted for)."""

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints, ValidationError, field_validator

from app.config import data_dir, load_pricing
from app.models.schemas import (
    CreatorCreate,
    Handles,
    Platform,
    WatchCandidate,
    WatchDiscovery,
    WatchReason,
    WatchSource,
    WatchStatus,
)
from app.services.cache import CacheMissError
from app.services.content import IngestedPost
from app.services.detection import (
    PLATFORM_SIGNALS,
    find_brand_hits,
    load_brand_terms,
    load_disclosure_terms,
    org_brands,
    post_text,
    tagged_account,
)
from app.services.indexing import fail_handleless, needs_index
from app.services.instagram_import import import_path as instagram_import_path
from app.services.orgs import add_creator, brand_key, find_sponsor, fold, normalize_handle
from app.services.tiktok_apify import import_path
from app.services.youtube import TrendingVideo, YouTubeClient, YouTubeError

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
HANDLE_FIELDS = ("youtube_handle", "tiktok_handle", "instagram_handle")
ID_FIELDS = ("youtube_channel_id", *HANDLE_FIELDS)
_LINK = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_INSTAGRAM_URL = re.compile(r"^(?:https?://)?(?:www\.)?instagram\.com/@?([^/?#\s]+)", re.IGNORECASE)


class ChromeDiscoveryRow(BaseModel):
    """One paid post found by the Claude-in-Chrome discovery run (#91), in
    `data/imports/chrome/discovery/*.json`."""

    platform: Platform
    handle: NonBlank
    display_name: str | None = None
    brand: NonBlank  # free text, as tagged or named in the post
    brand_handle: str | None = None  # the brand's account, when tagged
    brand_in_catalog: bool | None = None
    post_url: NonBlank
    posted_at: date
    disclosure: NonBlank
    found_via: Literal["brand", "hashtag", "artist"] | None = None

    @field_validator("posted_at", mode="before")
    @classmethod
    def _date_part(cls, value: object) -> object:
        if isinstance(value, str) and len(value) > 10:
            return value[:10]
        return value


@dataclass(frozen=True)
class Found:
    """A person a source found, with the reason it found them."""

    name: str
    platform: Platform
    source: WatchSource
    subject: str  # 'trending', the catalog brand, or 'manual'
    text: str
    evidence_url: str
    seen_on: date
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None  # '@x'
    tiktok_handle: str | None = None  # '@x'
    instagram_handle: str | None = None  # 'x'
    avatar_url: str | None = None


def handle_key(value: str | None) -> str | None:
    """A handle with `@`, spaces and case ignored; blank gives None."""
    text = (value or "").strip().lstrip("@").strip().casefold()
    return text or None


@dataclass(frozen=True)
class _Identity:
    name: str
    channel_id: str | None
    handles: frozenset[str]


def _identity(name: str, values: dict[str, str | None]) -> _Identity:
    keys = {k for f in HANDLE_FIELDS if (k := handle_key(values.get(f)))}
    return _Identity(
        fold(name), (values.get("youtube_channel_id") or "").strip() or None, frozenset(keys)
    )


def _row_identity(row: sqlite3.Row) -> _Identity:
    return _identity(row["name"], {f: row[f] for f in ID_FIELDS})


def _found_identity(found: Found) -> _Identity:
    return _identity(found.name, {f: getattr(found, f) for f in ID_FIELDS})


def same_person(a: _Identity, b: _Identity) -> bool:
    """Equal YouTube channel ids or any shared handle (any platform). A display name alone
    never makes two records one person: ids and reasons are never attached on a name."""
    if a.channel_id and a.channel_id == b.channel_id:
        return True
    return bool(a.handles & b.handles)


def _first(rows: Iterable[sqlite3.Row], who: _Identity) -> sqlite3.Row | None:
    return next((row for row in rows if same_person(_row_identity(row), who)), None)


def _instagram_handle(value: str) -> str:
    """`x`, `@x` and `https://www.instagram.com/x/` all give `x`."""
    text = value.strip()
    if match := _INSTAGRAM_URL.match(text):
        text = match.group(1)
    return text.lstrip("@").strip()


@cache
def _non_creator_lists() -> tuple[frozenset[str], frozenset[str]]:
    pricing = load_pricing()
    names = frozenset(k for n in pricing.watchlist_non_creator_names if (k := brand_key(n)))
    words = frozenset(fold(w) for w in pricing.watchlist_non_creator_words if w.strip())
    return names, words


def _is_catalog_name(conn: sqlite3.Connection, org_id: int, name: str) -> bool:
    """The whole name is a catalog brand or one of its variants (not merely starts with one)."""
    sponsor = find_sponsor(conn, org_id, name)
    if sponsor is None:
        return False
    key = brand_key(name)
    return any(brand_key(n) == key for n in (sponsor.brand, *sponsor.name_variants))


def is_non_creator(conn: sqlite3.Connection, org_id: int, name: str) -> bool:
    """A brand, studio, game publisher, streaming service, TV channel or label, not a person:
    the name is a catalog brand of the org, a name in `watchlist_non_creator_names`, or holds
    a word (or phrase) of `watchlist_non_creator_words`."""
    names, words = _non_creator_lists()
    if brand_key(name) in names or _is_catalog_name(conn, org_id, name):
        return True
    text = " " + " ".join(re.findall(r"\w+", fold(name))) + " "
    return any(f" {word} " in text for word in words)


def _lastrowid(cur: sqlite3.Cursor) -> int:
    if cur.lastrowid is None:
        raise RuntimeError("INSERT returned no row id")
    return cur.lastrowid


def _upsert_reason(conn: sqlite3.Connection, candidate_id: int, found: Found) -> None:
    """One reason per (source, subject); the newest evidence wins, a tie keeps the first."""
    existing = conn.execute(
        "SELECT id, seen_on FROM watch_reasons WHERE candidate_id = ? AND source = ?"
        " AND subject = ?",
        (candidate_id, found.source, found.subject),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO watch_reasons (candidate_id, source, subject, text, evidence_url,"
            " seen_on) VALUES (?, ?, ?, ?, ?, ?)",
            (
                candidate_id,
                found.source,
                found.subject,
                found.text,
                found.evidence_url,
                found.seen_on.isoformat(),
            ),
        )
    elif found.seen_on.isoformat() > existing["seen_on"]:
        conn.execute(
            "UPDATE watch_reasons SET text = ?, evidence_url = ?, seen_on = ? WHERE id = ?",
            (found.text, found.evidence_url, found.seen_on.isoformat(), existing["id"]),
        )


def _fill_handles(conn: sqlite3.Connection, candidate_id: int, found: Found, today: date) -> None:
    conn.execute(
        "UPDATE watch_candidates SET youtube_channel_id = COALESCE(youtube_channel_id, ?),"
        " youtube_handle = COALESCE(youtube_handle, ?), tiktok_handle = COALESCE(tiktok_handle, ?),"
        " instagram_handle = COALESCE(instagram_handle, ?), avatar_url = COALESCE(avatar_url, ?),"
        " last_seen = MAX(last_seen, ?) WHERE id = ?",
        (
            found.youtube_channel_id,
            found.youtube_handle,
            found.tiktok_handle,
            found.instagram_handle,
            found.avatar_url,
            today.isoformat(),
            candidate_id,
        ),
    )


def _insert_candidate(
    conn: sqlite3.Connection,
    org_id: int,
    found: Found,
    today: date,
    *,
    name: str,
    status: WatchStatus = "candidate",
    creator_id: int | None = None,
) -> int:
    return _lastrowid(
        conn.execute(
            "INSERT INTO watch_candidates (org_id, name, platform, youtube_channel_id,"
            " youtube_handle, tiktok_handle, instagram_handle, avatar_url, status, creator_id,"
            " first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                org_id,
                name,
                found.platform,
                found.youtube_channel_id,
                found.youtube_handle,
                found.tiktok_handle,
                found.instagram_handle,
                found.avatar_url,
                status,
                creator_id,
                today.isoformat(),
                today.isoformat(),
            ),
        )
    )


def record_found(
    conn: sqlite3.Connection,
    org_id: int,
    found: Found,
    today: date,
    *,
    for_creator: int | None = None,
) -> tuple[int | None, bool]:
    """Stores what a source found. Returns the candidate id (None when the person is on the
    roster, not a creator, or found by trending alone) and whether a candidate was created. A
    person already a candidate gets the missing handles and the reason; an outside creator not
    yet a candidate becomes a `watching` one. YouTube trending is evidence only: it adds a
    reason to an existing candidate and never creates one. People match on a channel id or a
    handle only, never on a display name. `for_creator` (an agency add) never reuses a
    candidate linked to another creator: it gets its own."""
    if found.source != "manual" and is_non_creator(conn, org_id, found.name):
        return None, False
    who = _found_identity(found)
    creators = conn.execute(
        "SELECT * FROM creators WHERE org_id = ? ORDER BY id", (org_id,)
    ).fetchall()
    if _first((r for r in creators if r["is_roster"]), who):
        return None, False
    candidates = conn.execute(
        "SELECT * FROM watch_candidates WHERE org_id = ? ORDER BY id", (org_id,)
    ).fetchall()
    linked = {r["creator_id"] for r in candidates if r["creator_id"] is not None}
    if for_creator is not None:
        candidates = [r for r in candidates if r["creator_id"] in (None, for_creator)]
    created = False
    if match := _first(candidates, who):
        candidate_id: int = match["id"]
        _fill_handles(conn, candidate_id, found, today)
    elif found.source == "youtube_trending":
        return None, False
    else:
        if for_creator is not None:
            outside = next((r for r in creators if r["id"] == for_creator), None)
        else:
            outside = _first((r for r in creators if r["id"] not in linked), who)
        if outside is None:
            candidate_id = _insert_candidate(conn, org_id, found, today, name=found.name)
        else:
            candidate_id = _insert_candidate(
                conn,
                org_id,
                found,
                today,
                name=outside["name"],
                status="watching",
                creator_id=outside["id"],
            )
            conn.execute(
                "UPDATE watch_candidates SET youtube_channel_id = COALESCE(?, youtube_channel_id),"
                " youtube_handle = COALESCE(?, youtube_handle),"
                " tiktok_handle = COALESCE(?, tiktok_handle),"
                " instagram_handle = COALESCE(?, instagram_handle) WHERE id = ?",
                (*(outside[f] for f in ID_FIELDS), candidate_id),
            )
        created = True
    _upsert_reason(conn, candidate_id, found)
    conn.commit()
    return candidate_id, created


def _reasons(conn: sqlite3.Connection, candidate_id: int) -> list[WatchReason]:
    rows = conn.execute(
        "SELECT * FROM watch_reasons WHERE candidate_id = ? ORDER BY seen_on DESC, id",
        (candidate_id,),
    )
    return [
        WatchReason(
            source=r["source"],
            text=r["text"],
            evidence_url=r["evidence_url"],
            seen_on=date.fromisoformat(r["seen_on"]),
        )
        for r in rows
    ]


def _candidate(conn: sqlite3.Connection, row: sqlite3.Row) -> WatchCandidate:
    return WatchCandidate(
        id=row["id"],
        name=row["name"],
        platform=row["platform"],
        handles=Handles(**{f: row[f] for f in ID_FIELDS}),
        avatar_url=row["avatar_url"],
        status=row["status"],
        creator_id=row["creator_id"],
        first_seen=date.fromisoformat(row["first_seen"]),
        last_seen=date.fromisoformat(row["last_seen"]),
        reasons=_reasons(conn, row["id"]),
    )


def list_candidates(
    conn: sqlite3.Connection, org_id: int, status: WatchStatus | None = None
) -> list[WatchCandidate]:
    """Strongest first: a paid post before none, then the most reasons, then the newest
    evidence, then the oldest id."""
    rows = conn.execute(
        "SELECT c.* FROM watch_candidates c"
        " LEFT JOIN watch_reasons r ON r.candidate_id = c.id"
        " WHERE c.org_id = ? AND (? IS NULL OR c.status = ?)"
        " GROUP BY c.id ORDER BY MAX(r.source = 'paid_post') DESC, COUNT(r.id) DESC,"
        " MAX(r.seen_on) DESC, c.id",
        (org_id, status, status),
    ).fetchall()
    return [_candidate(conn, row) for row in rows]


def get_candidate(
    conn: sqlite3.Connection, org_id: int, candidate_id: int
) -> WatchCandidate | None:
    row = conn.execute(
        "SELECT * FROM watch_candidates WHERE id = ? AND org_id = ?", (candidate_id, org_id)
    ).fetchone()
    return _candidate(conn, row) if row else None


# --- Sources -----------------------------------------------------------------------------


def trending_found(videos: list[TrendingVideo], day: date) -> list[Found]:
    """One `Found` per channel, at its best position on the chart of `day`."""
    best: dict[str, TrendingVideo] = {}
    for video in videos:
        if video.channel_id not in best or video.position < best[video.channel_id].position:
            best[video.channel_id] = video
    return [
        Found(
            name=v.channel_title or v.channel_handle or v.channel_id,
            platform="youtube",
            source="youtube_trending",
            subject="trending",
            text=f"Trending in Romania, position {v.position} on {day.isoformat()}",
            evidence_url=v.url,
            seen_on=day,
            youtube_channel_id=v.channel_id,
            youtube_handle=v.channel_handle,
            avatar_url=v.avatar_url,
        )
        for v in sorted(best.values(), key=lambda v: v.position)
    ]


UNNAMED_BRAND = "a brand it does not name"


def trending_paid_found(
    conn: sqlite3.Connection,
    org_id: int,
    videos: list[TrendingVideo],
    posts: Sequence[IngestedPost],
) -> list[Found]:
    """One `paid_post` per trending video whose creator declared paid promotion on YouTube
    (the Data API flag in `posts`), in chart order. The brand is the first catalog brand in
    the title or description, else the account the description tags (not one inside a link,
    not the channel itself), else unnamed."""
    paid = {p.external_id: p for p in posts if p.is_sponsored}
    brands = org_brands(conn, org_id, load_brand_terms())
    found: list[Found] = []
    for video in videos:
        post = paid.get(video.video_id)
        if post is None:
            continue
        text = post_text(post.title, post.caption, [])
        hits = find_brand_hits(text, brands)
        if hits:
            brand = subject = hits[0].brand
        elif account := tagged_account(_LINK.sub(" ", text), video.channel_handle):
            brand, subject = account, brand_key(account) or account.lower()
        else:
            brand, subject = UNNAMED_BRAND, "unnamed"
        posted = date.fromisoformat(post.posted_at[:10]) if post.posted_at else None
        on = posted.isoformat() if posted else "an unknown date"
        found.append(
            Found(
                name=video.channel_title or video.channel_handle or video.channel_id,
                platform="youtube",
                source="paid_post",
                subject=subject,
                text=f"Paid post for {brand} on {on} (YouTube paid promotion label)",
                evidence_url=video.url,
                seen_on=posted or date.today(),
                youtube_channel_id=video.channel_id,
                youtube_handle=video.channel_handle,
                avatar_url=video.avatar_url,
            )
        )
    return found


def discovery_dir() -> Path:
    return data_dir() / "imports" / "chrome" / "discovery"


def _paid_found(row: ChromeDiscoveryRow, brand: str, subject: str) -> Found:
    handle = row.handle.strip()
    handles: dict[str, str | None] = {}
    if row.platform == "instagram":
        handles["instagram_handle"] = _instagram_handle(handle)
    else:
        handles[f"{row.platform}_handle"] = normalize_handle(handle, row.platform)
    return Found(
        name=(row.display_name or "").strip()
        or (_instagram_handle(handle) if row.platform == "instagram" else handle.lstrip("@")),
        platform=row.platform,
        source="paid_post",
        subject=subject,
        text=f"Paid post for {brand} on {row.posted_at.isoformat()}",
        evidence_url=row.post_url,
        seen_on=row.posted_at,
        **handles,
    )


def is_paid_disclosure(text: str) -> bool:
    """The text holds a disclosure term of the ledger (#ad, #publicitate, ...) or a platform's
    paid-partnership label, ignoring case and diacritics."""
    folded = fold(text)
    if "paid partnership" in folded or "paid promotion" in folded:
        return True
    if any(fold(label) in folded for label in PLATFORM_SIGNALS.values()):
        return True
    return any(fold(t.term) in folded for t in load_disclosure_terms())


def discovery_found(
    conn: sqlite3.Connection, org_id: int, directory: Path
) -> tuple[list[Found], list[str]]:
    """Paid posts from every `*.json` file in `directory`, whatever the brand: a catalog brand
    is named as in the catalog, any other as written. A file that is not a JSON list, and rows
    that do not validate, are skipped with a note."""
    if not directory.is_dir():
        return [], [f"No Chrome discovery files: {directory} does not exist"]
    found: list[Found] = []
    notes: list[str] = []
    for path in sorted(directory.glob("*.json")):
        try:
            items: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            items = None
        if not isinstance(items, list):
            notes.append(f"{path.name} is not a JSON list of paid posts: skipped")
            continue
        invalid = 0
        unpaid = 0
        for item in items:  # pyright: ignore[reportUnknownVariableType]
            try:
                row = ChromeDiscoveryRow.model_validate(item)
            except ValidationError:
                invalid += 1
                continue
            if not is_paid_disclosure(row.disclosure):
                unpaid += 1
                continue
            sponsor = find_sponsor(conn, org_id, row.brand)
            if sponsor:
                found.append(_paid_found(row, sponsor.brand, sponsor.brand))
            else:  # one reason per brand however it is written
                written = row.brand.strip()
                found.append(_paid_found(row, written, brand_key(written) or written))
        if invalid:
            notes.append(f"{path.name}: {invalid} invalid row{'s' if invalid > 1 else ''} skipped")
        if unpaid:
            notes.append(
                f"{path.name}: {unpaid} row{'s' if unpaid > 1 else ''} without a paid"
                " disclosure skipped"
            )
    return found, notes


# --- Promotion and discovery -------------------------------------------------------------


class MissingReasonError(ValueError):
    """The candidate has no paid post (or agency add) with evidence: it cannot be watched.
    Trending alone never promotes."""


class RosterClashError(ValueError):
    """The candidate is a roster creator of the org. args[0] is the creator's name."""


def _candidate_row(conn: sqlite3.Connection, org_id: int, candidate_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM watch_candidates WHERE id = ? AND org_id = ?", (candidate_id, org_id)
    ).fetchone()


def _set_watching(conn: sqlite3.Connection, candidate_id: int, creator_id: int) -> None:
    conn.execute(
        "UPDATE watch_candidates SET status = 'watching', creator_id = ? WHERE id = ?",
        (creator_id, candidate_id),
    )
    conn.commit()


def watch_candidate(
    conn: sqlite3.Connection, org_id: int, candidate_id: int
) -> tuple[WatchCandidate, int | None] | None:
    """Promotes the candidate to an outside creator and marks it `watching`. Returns the
    candidate and the creator id to index (None when nothing new needs indexing), or None when
    the org has no such candidate. Raises `MissingReasonError` (nothing written) and
    `RosterClashError`."""
    row = _candidate_row(conn, org_id, candidate_id)
    if row is None:
        return None
    if row["status"] == "watching" and row["creator_id"] is not None:
        return _candidate(conn, row), None
    if not conn.execute(
        "SELECT 1 FROM watch_reasons WHERE candidate_id = ? AND source IN ('paid_post', 'manual')",
        (candidate_id,),
    ).fetchone():
        raise MissingReasonError(row["name"])
    if row["creator_id"] is not None:  # watched before, then dismissed
        creator_id: int = row["creator_id"]
        status = conn.execute(
            "SELECT index_status FROM creators WHERE id = ?", (creator_id,)
        ).fetchone()
        _set_watching(conn, candidate_id, creator_id)
        index = creator_id if status and status["index_status"] != "ready" else None
        return _candidate(conn, _candidate_row(conn, org_id, candidate_id) or row), index
    who = _row_identity(row)
    creators = conn.execute(
        "SELECT * FROM creators WHERE org_id = ? ORDER BY id", (org_id,)
    ).fetchall()
    # Promotion also refuses a roster creator of the same name: add_creator would merge into it.
    rosters = [r for r in creators if r["is_roster"]]
    if roster := _first(rosters, who) or next(
        (r for r in rosters if fold(r["name"]) == who.name), None
    ):
        raise RosterClashError(roster["name"])
    linked = {
        r[0]
        for r in conn.execute(
            "SELECT creator_id FROM watch_candidates WHERE org_id = ? AND creator_id IS NOT NULL"
            " AND id != ?",
            (org_id, candidate_id),
        )
    }
    existing = _first((r for r in creators if r["id"] not in linked), who)
    if existing is None:  # same name as a roster creator is a clash, as add_creator would merge
        existing = next((r for r in creators if r["name"] == row["name"]), None)
    if existing is not None:
        creator_id = existing["id"]
        conn.execute(
            "UPDATE creators SET youtube_channel_id = COALESCE(youtube_channel_id, ?),"
            " youtube_handle = COALESCE(youtube_handle, ?),"
            " tiktok_handle = COALESCE(tiktok_handle, ?),"
            " instagram_handle = COALESCE(instagram_handle, ?) WHERE id = ?",
            (*(row[f] for f in ID_FIELDS), creator_id),
        )
    else:
        creator, _ = add_creator(
            conn,
            org_id,
            CreatorCreate(name=row["name"], is_roster=False, **{f: row[f] for f in ID_FIELDS}),
        )
        creator_id = creator.id
    _set_watching(conn, candidate_id, creator_id)
    promoted = _candidate_row(conn, org_id, candidate_id) or row
    return _candidate(conn, promoted), creator_id


def dismiss_candidate(
    conn: sqlite3.Connection, org_id: int, candidate_id: int
) -> WatchCandidate | None:
    """Marks the candidate `dismissed`: discovery still refreshes its reasons, never promotes it."""
    if _candidate_row(conn, org_id, candidate_id) is None:
        return None
    conn.execute("UPDATE watch_candidates SET status = 'dismissed' WHERE id = ?", (candidate_id,))
    conn.commit()
    return get_candidate(conn, org_id, candidate_id)


def _export_note(candidate: WatchCandidate) -> str | None:
    """What indexing will lack for a promoted creator with no YouTube channel or handle."""
    h = candidate.handles
    if h.youtube_channel_id or h.youtube_handle:
        return None
    if h.tiktok_handle:
        if import_path(h.tiktok_handle).exists():
            return None
        return f"TikTok {h.tiktok_handle} has no Chrome export: indexing will use Apify"
    if h.instagram_handle:
        if instagram_import_path(h.instagram_handle).exists():
            return None
        return f"Instagram {h.instagram_handle} has no import file yet: indexing needs one (#91)"
    return None


def discover(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: YouTubeClient | None,
    today: date,
    top_n: int,
    *,
    trending_results: int = 50,
) -> tuple[WatchDiscovery, list[int]]:
    """Records the paid posts, then adds YouTube trending as evidence to the candidates they
    made, then promotes candidates with a paid post, strongest first, until the org watches
    `top_n`. Returns the result and the creator ids to index."""
    notes: list[str] = []
    paid, notes = discovery_found(conn, org_id, discovery_dir())
    new = 0
    for item in paid:
        _, created = record_found(conn, org_id, item, today)
        new += created
    # A trending video with YouTube's paid flag is a paid post. Otherwise trending only adds
    # evidence to people a paid post already found.
    if youtube is None:
        notes.append("YOUTUBE_API_KEY is not set: YouTube trending skipped")
    else:
        try:
            chart = youtube.trending(today, "RO", trending_results)
        except CacheMissError:
            notes.append("YouTube trending is not cached in demo mode: skipped")
        except YouTubeError as error:
            notes.append(f"YouTube trending skipped: {error}")
        else:
            new += _record_trending_paid(conn, org_id, youtube, chart, today, notes)
            trending = trending_found(chart, today)
            matched = sum(
                record_found(conn, org_id, item, today)[0] is not None for item in trending
            )
            notes.append(
                f"YouTube trending: {matched} of {len(trending)} channels matched a candidate"
                " (trending alone never adds one)"
            )
    watching = conn.execute(
        "SELECT COUNT(*) FROM watch_candidates w JOIN creators c ON c.id = w.creator_id"
        " WHERE w.org_id = ? AND w.status = 'watching' AND c.is_roster = 0",
        (org_id,),
    ).fetchone()[0]
    promoted: list[int] = []
    to_index: list[int] = []
    for candidate in list_candidates(conn, org_id, "candidate"):
        if watching >= top_n:
            break
        if not any(r.source == "paid_post" for r in candidate.reasons):
            continue
        try:
            result = watch_candidate(conn, org_id, candidate.id)
        except MissingReasonError:
            continue
        except RosterClashError as error:
            notes.append(f"{candidate.name} not watched: {error.args[0]} is on the roster")
            continue
        if result is None:
            continue
        watched, creator_id = result
        watching += 1
        promoted.append(watched.id)
        if creator_id is not None:
            to_index.append(creator_id)
        if note := _export_note(watched):
            notes.append(note)
    fail_handleless(conn, org_id, to_index)
    result = WatchDiscovery(
        new_candidates=new,
        promoted_ids=promoted,
        notes=notes,
        candidates=list_candidates(conn, org_id),
    )
    return result, needs_index(conn, org_id, to_index)


def _record_trending_paid(
    conn: sqlite3.Connection,
    org_id: int,
    youtube: YouTubeClient,
    chart: list[TrendingVideo],
    today: date,
    notes: list[str],
) -> int:
    """Reads the paid flag of the chart's videos (1 unit) and records the paid ones. Returns
    how many candidates that created."""
    try:
        posts = youtube.videos([v.video_id for v in chart])
    except CacheMissError:
        notes.append("YouTube paid flags of trending are not cached in demo mode: skipped")
        return 0
    except YouTubeError as error:
        notes.append(f"YouTube paid flags of trending skipped: {error}")
        return 0
    paid = trending_paid_found(conn, org_id, chart, posts)
    created = sum(record_found(conn, org_id, item, today)[1] for item in paid)
    notes.append(
        f"YouTube trending: {len(paid)} paid video{'' if len(paid) == 1 else 's'}"
        f" (paid promotion label), {created} new candidate{'' if created == 1 else 's'}"
    )
    return created


# --- Hand-added watchlist creators -------------------------------------------------------


def profile_url(row: sqlite3.Row) -> str | None:
    """The creator's public profile, readable form first: YouTube handle, YouTube channel,
    TikTok, Instagram. None without any handle."""
    if h := handle_key(row["youtube_handle"]):
        return f"https://www.youtube.com/@{h}"
    if channel := (row["youtube_channel_id"] or "").strip():
        return f"https://www.youtube.com/channel/{channel}"
    if h := handle_key(row["tiktok_handle"]):
        return f"https://www.tiktok.com/@{h}"
    if h := handle_key(row["instagram_handle"]):
        return f"https://www.instagram.com/{h}/"
    return None


def record_manual_reasons(
    conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int], today: date
) -> None:
    """Every given watchlist creator not yet linked to a candidate gets one, `watching`, with
    the reason "Added by the agency on <today>" and its profile as evidence. A matching
    unlinked candidate is reused. A creator with no handle has no evidence: nothing is stored."""
    for creator_id in dict.fromkeys(creator_ids):
        row = conn.execute(
            "SELECT * FROM creators WHERE id = ? AND org_id = ? AND is_roster = 0",
            (creator_id, org_id),
        ).fetchone()
        if (
            row is None
            or conn.execute(
                "SELECT 1 FROM watch_candidates WHERE creator_id = ?", (creator_id,)
            ).fetchone()
        ):
            continue
        url = profile_url(row)
        if url is None:
            continue
        platform: Platform = (
            "youtube"
            if row["youtube_handle"] or row["youtube_channel_id"]
            else "tiktok"
            if row["tiktok_handle"]
            else "instagram"
        )
        found = Found(
            name=row["name"],
            platform=platform,
            source="manual",
            subject="manual",
            text=f"Added by the agency on {today.isoformat()}",
            evidence_url=url,
            seen_on=today,
            **{f: row[f] for f in ID_FIELDS},
        )
        candidate_id, _ = record_found(conn, org_id, found, today, for_creator=creator_id)
        if candidate_id is not None:
            conn.execute(
                "UPDATE watch_candidates SET status = 'watching', creator_id = ?"
                " WHERE id = ? AND creator_id IS NULL",
                (creator_id, candidate_id),
            )
            conn.commit()
