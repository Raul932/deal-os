"""Ingest one creator end to end: the latest YouTube videos, TikTok posts and Instagram posts
(up to `POSTS_KEPT` each) into `content_items`, then the creator metrics. Sets `index_status`
along the way, so the on-demand indexing of a new creator (#52) reuses it. `scripts/ingest.py` is a
CLI over it."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field

import httpx2

from app.services import instagram_import, story_import
from app.services.avatars import ensure_picture
from app.services.cache import CacheMissError
from app.services.content import IngestedPost, refresh_creator_metrics, upsert_content_items
from app.services.tiktok_apify import latest_posts
from app.services.youtube import YouTubeClient
from app.services.youtube_paid import apply_paid_flags, load_paid_flags


class IngestError(RuntimeError):
    """A creator cannot be ingested as configured (a missing key, an unknown handle)."""


@dataclass
class IngestReport:
    creator: str
    youtube: int
    tiktok: int
    instagram: int
    median_views_10: int | None
    comments_to_views: float | None
    error: str | None
    warnings: list[str] = field(default_factory=list[str])
    """Import files skipped as malformed or oversized: the creator is still ingested."""
    stories: int = 0  # Instagram and TikTok stories from the Chrome export (#114)


def select_creators(
    conn: sqlite3.Connection,
    org_id: int,
    names: Sequence[str],
    *,
    roster: bool = False,
    watchlist: bool = False,
) -> list[sqlite3.Row]:
    """The named creators (case-insensitive), then the roster and/or the watchlist, each once."""
    rows: list[sqlite3.Row] = []
    for name in names:
        row = conn.execute(
            "SELECT * FROM creators WHERE org_id = ? AND lower(name) = lower(?)", (org_id, name)
        ).fetchone()
        if row is None:
            raise ValueError(f"unknown creator: {name}")
        rows.append(row)
    for flag, is_roster in ((roster, 1), (watchlist, 0)):
        if flag:
            rows += conn.execute(
                "SELECT * FROM creators WHERE org_id = ? AND is_roster = ? ORDER BY id",
                (org_id, is_roster),
            ).fetchall()
    seen: set[int] = set()
    unique: list[sqlite3.Row] = []
    for row in rows:
        if row["id"] not in seen:
            seen.add(row["id"])
            unique.append(row)
    return unique


def set_status(
    conn: sqlite3.Connection, creator_id: int, status: str, error: str | None = None
) -> None:
    conn.execute(
        "UPDATE creators SET index_status = ?, index_error = ? WHERE id = ?",
        (status, error, creator_id),
    )
    conn.commit()


# The request shape cached before #93 (10 uploads). Under DEMO_MODE only the cache answers, so a
# channel cached with it keeps working.
LEGACY_YOUTUBE_LIMIT = 10


def fetch_youtube_posts(
    conn: sqlite3.Connection,
    creator: sqlite3.Row,
    youtube: YouTubeClient | None,
    warnings: list[str] | None = None,
) -> list[IngestedPost]:
    """The creator's latest YouTube videos, plus older videos the Chrome export flags as paid,
    with `is_sponsored` from that export; [] without a channel or handle. A handle without a
    channel ID is resolved first and the ID saved. Raises `IngestError` without a client or for
    an unknown handle, and the client's errors."""
    channel_id: str | None = creator["youtube_channel_id"]
    handle: str | None = creator["youtube_handle"]
    if not channel_id and not handle:
        return []
    if youtube is None:
        raise IngestError("YOUTUBE_API_KEY is not set")
    if not channel_id:
        assert handle is not None
        channel_id = youtube.resolve_channel_id(handle)
        if channel_id is None:
            raise IngestError(f"no YouTube channel has the handle {handle}")
        conn.execute(
            "UPDATE creators SET youtube_channel_id = ? WHERE id = ?", (channel_id, creator["id"])
        )
        conn.commit()
    try:
        videos = youtube.latest_videos(channel_id)
    except CacheMissError:
        videos = youtube.latest_videos(channel_id, LEGACY_YOUTUBE_LIMIT)
    flags = load_paid_flags(handle, channel_id, warnings)
    have = {v.external_id for v in videos}
    missing = [vid for vid, paid in flags.items() if paid and vid not in have]
    if missing:
        try:
            videos += youtube.videos(missing)
        except CacheMissError:
            pass  # DEMO_MODE: the older flagged videos were never cached
    return apply_paid_flags(videos, flags)


def fetch_tiktok_posts(
    creator: sqlite3.Row,
    token: str | None,
    http: httpx2.Client | None = None,
    *,
    refresh: bool = False,
) -> list[IngestedPost]:
    """The creator's latest TikTok posts; [] without a handle. Raises `ApifyError`."""
    handle: str | None = creator["tiktok_handle"]
    if not handle:
        return []
    return latest_posts(handle, token, http, refresh=refresh)


def fetch_instagram_posts(
    creator: sqlite3.Row, warnings: list[str] | None = None
) -> list[IngestedPost]:
    """The creator's Instagram posts from the import file; [] without a handle or a file."""
    handle: str | None = creator["instagram_handle"]
    if not handle:
        return []
    return instagram_import.latest_posts(handle, warnings)


def ingest_creator(
    conn: sqlite3.Connection,
    creator: sqlite3.Row,
    youtube: YouTubeClient | None,
    tiktok_token: str | None,
    *,
    refresh: bool = False,
    http: httpx2.Client | None = None,
) -> IngestReport:
    """Fetches and stores every platform. A platform with no handle is skipped. Any failure
    marks this creator `failed` with the reason and is returned, never raised."""
    creator_id: int = creator["id"]
    report = IngestReport(creator["name"], 0, 0, 0, None, None, None)
    set_status(conn, creator_id, "indexing")
    errors: list[str] = []
    try:
        videos = fetch_youtube_posts(conn, creator, youtube, report.warnings)
        report.youtube = upsert_content_items(conn, creator_id, videos)
    except Exception as error:  # noqa: BLE001 - one creator's failure never stops the others
        errors.append(str(error) or type(error).__name__)
    try:
        posts = fetch_tiktok_posts(creator, tiktok_token, http, refresh=refresh)
        report.tiktok = upsert_content_items(conn, creator_id, posts)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) or type(error).__name__)
    # The profile picture (#207), after the TikTok step: that step has just cached the profile
    # run, so the picture reads it and never starts the paid actor again. Re-read the row: the
    # YouTube step may have just saved the channel ID.
    # A picture failure is a warning only: it never fails or flags the creator.
    try:
        current = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
        ensure_picture(conn, current, youtube, tiktok_token, http, refresh=refresh)
    except Exception as error:  # noqa: BLE001
        report.warnings.append(f"picture: {str(error) or type(error).__name__}")
    try:
        report.instagram = upsert_content_items(
            conn, creator_id, fetch_instagram_posts(creator, report.warnings)
        )
        if creator["instagram_handle"]:
            followers = instagram_import.profile_followers(
                creator["instagram_handle"], report.warnings
            )
            if followers is not None:
                conn.execute(
                    "UPDATE creators SET instagram_followers = ? WHERE id = ?",
                    (followers, creator_id),
                )
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) or type(error).__name__)
    story_handles: tuple[tuple[story_import.StoryPlatform, str | None], ...] = (
        ("instagram", creator["instagram_handle"]),
        ("tiktok", creator["tiktok_handle"]),
    )
    for platform, handle in story_handles:
        if not handle:
            continue
        try:
            stories = story_import.latest_stories(platform, handle, report.warnings)
            report.stories += upsert_content_items(conn, creator_id, stories)
        except Exception as error:  # noqa: BLE001
            errors.append(str(error) or type(error).__name__)
    try:
        report.median_views_10, report.comments_to_views = refresh_creator_metrics(conn, creator_id)
    except Exception as error:  # noqa: BLE001
        errors.append(str(error) or type(error).__name__)
    if errors:
        report.error = errors[0]
        set_status(conn, creator_id, "failed", report.error)
        return report
    set_status(conn, creator_id, "ready")
    return report
