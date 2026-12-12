"""The watchlist: outside creators found by a source with a reason and an evidence link,
ranked strongest first, promoted into `is_roster=false` creators and indexed.

A candidate is one person (`watch_candidates`); each source and subject that found them is one
reason (`watch_reasons`: one per trending chart, one per catalog brand they posted for)."""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, StringConstraints, ValidationError, field_validator

from app.config import data_dir
from app.models.schemas import (
    Handles,
    Platform,
    WatchCandidate,
    WatchReason,
    WatchSource,
    WatchStatus,
)
from app.services.orgs import find_sponsor, fold, normalize_handle
from app.services.youtube import TrendingVideo

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
HANDLE_FIELDS = ("youtube_handle", "tiktok_handle", "instagram_handle")
ID_FIELDS = ("youtube_channel_id", *HANDLE_FIELDS)


class ChromeDiscoveryRow(BaseModel):
    """One paid post found by the Claude-in-Chrome discovery run (#91), in
    `data/imports/chrome/discovery/*.json`."""

    platform: Platform
    handle: NonBlank
    display_name: str | None = None
    brand: NonBlank
    post_url: NonBlank
    posted_at: date
    disclosure: NonBlank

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
    """Equal YouTube channel ids, any shared handle (any platform), or equal folded names."""
    if a.channel_id and a.channel_id == b.channel_id:
        return True
    if a.handles & b.handles:
        return True
    return bool(a.name) and a.name == b.name


def _first(rows: Iterable[sqlite3.Row], who: _Identity) -> sqlite3.Row | None:
    return next((row for row in rows if same_person(_row_identity(row), who)), None)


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
    conn: sqlite3.Connection, org_id: int, found: Found, today: date
) -> tuple[int | None, bool]:
    """Stores what a source found. Returns the candidate id (None when the person is on the
    roster) and whether a candidate was created. A person already a candidate gets the missing
    handles and the reason; an outside creator not yet a candidate becomes a `watching` one."""
    who = _found_identity(found)
    creators = conn.execute(
        "SELECT * FROM creators WHERE org_id = ? ORDER BY id", (org_id,)
    ).fetchall()
    if _first((r for r in creators if r["is_roster"]), who):
        return None, False
    candidates = conn.execute(
        "SELECT * FROM watch_candidates WHERE org_id = ? ORDER BY id", (org_id,)
    ).fetchall()
    created = False
    if match := _first(candidates, who):
        candidate_id: int = match["id"]
        _fill_handles(conn, candidate_id, found, today)
    else:
        linked = {r["creator_id"] for r in candidates if r["creator_id"] is not None}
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
    """Strongest first: the most reasons, then the newest evidence, then the oldest id."""
    rows = conn.execute(
        "SELECT c.* FROM watch_candidates c"
        " LEFT JOIN watch_reasons r ON r.candidate_id = c.id"
        " WHERE c.org_id = ? AND (? IS NULL OR c.status = ?)"
        " GROUP BY c.id ORDER BY COUNT(r.id) DESC, MAX(r.seen_on) DESC, c.id",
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


def discovery_dir() -> Path:
    return data_dir() / "imports" / "chrome" / "discovery"


def _paid_found(row: ChromeDiscoveryRow, brand: str) -> Found:
    handle = row.handle.strip()
    handles: dict[str, str | None] = {}
    if row.platform == "instagram":
        handles["instagram_handle"] = handle.lstrip("@")
    else:
        handles[f"{row.platform}_handle"] = normalize_handle(handle, row.platform)
    return Found(
        name=(row.display_name or "").strip() or handle.lstrip("@"),
        platform=row.platform,
        source="paid_post",
        subject=brand,
        text=f"Paid post for {brand} on {row.posted_at.isoformat()}",
        evidence_url=row.post_url,
        seen_on=row.posted_at,
        **handles,
    )


def discovery_found(
    conn: sqlite3.Connection, org_id: int, directory: Path
) -> tuple[list[Found], list[str]]:
    """Paid posts for the org's catalog brands from every `*.json` file in `directory`. A file
    that is not a JSON list, and rows that do not validate, are skipped with a note."""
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
        for item in items:  # pyright: ignore[reportUnknownVariableType]
            try:
                row = ChromeDiscoveryRow.model_validate(item)
            except ValidationError:
                invalid += 1
                continue
            sponsor = find_sponsor(conn, org_id, row.brand)
            if sponsor is not None:
                found.append(_paid_found(row, sponsor.brand))
        if invalid:
            notes.append(f"{path.name}: {invalid} invalid row{'s' if invalid > 1 else ''} skipped")
    return found, notes
