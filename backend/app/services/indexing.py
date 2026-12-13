"""On-demand indexing of a creator added from the app (#52): posts, metrics and Layer 1, run in
the background after the request that added it has answered.

A run has two phases. The first platform (YouTube when the creator has it, else TikTok) makes
the creator `ready`; a failure there makes it `failed` with the reason. TikTok follows as a
second phase, so a slow Apify run never holds `ready` back; its failure only leaves a
`TikTok: ...` note. A `ready` creator with YouTube videos then gets its audience estimated
from their comments (#17); a failure there is logged and the creator stays `ready`. Last, a
`ready` creator with posts gets its content profile (#131), with the same rule on failure. A
run never raises and never leaves the creator `indexing`."""

import logging
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass

import httpx2

from app.models.db import connect
from app.services.audience import index_audience
from app.services.avatars import ensure_picture
from app.services.content import IngestedPost, refresh_creator_metrics, upsert_content_items
from app.services.content_profile import ProfileBudget, build_content_profile
from app.services.ingest import (
    fetch_instagram_posts,
    fetch_tiktok_posts,
    fetch_youtube_posts,
    set_status,
)
from app.services.ledger import detect_creator
from app.services.llm import LlmQuotaError
from app.services.vectors import comments_collection
from app.services.youtube import YouTubeClient

log = logging.getLogger(__name__)

RESTARTED = "Indexing stopped when the server restarted: press reindex"
NO_HANDLE = "No YouTube, TikTok or Instagram handle"


@dataclass(frozen=True)
class IndexDeps:
    """What a background run needs from outside: the YouTube client (None without a key), the
    Apify token and an HTTP client for TikTok and cover downloads (None = a default one). The
    Influencers.club key is used by Future Stars discovery only."""

    youtube: YouTubeClient | None
    tiktok_token: str | None
    http: httpx2.Client | None = None
    influencers_club_key: str | None = None


_running: set[int] = set()
_lock = threading.Lock()


def claim(creator_id: int) -> bool:
    """Marks the creator as being indexed in this process. False if it already is."""
    with _lock:
        if creator_id in _running:
            return False
        _running.add(creator_id)
        return True


def release(creator_id: int) -> None:
    with _lock:
        _running.discard(creator_id)


def _reason(error: BaseException) -> str:
    return str(error) or type(error).__name__


def _store(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    posts: list[IngestedPost],
    deps: IndexDeps,
) -> None:
    upsert_content_items(conn, creator_id, posts)
    refresh_creator_metrics(conn, creator_id)
    detect_creator(conn, org_id, creator_id, http=deps.http)


def _instagram_phase(
    conn: sqlite3.Connection, org_id: int, creator: sqlite3.Row, deps: IndexDeps
) -> tuple[bool, str | None]:
    """Instagram posts from the import file (no network). Returns (ok, note): `note` says why
    the phase failed or that a malformed file was skipped. A handle with no file is not an
    error."""
    warnings: list[str] = []
    try:
        posts = fetch_instagram_posts(creator, warnings)
        _store(conn, org_id, creator["id"], posts, deps)
    except Exception as error:  # noqa: BLE001 - the reason is shown on the creator
        conn.rollback()
        return False, f"Instagram: {_reason(error)}"
    return True, f"Instagram: {warnings[0]}" if warnings else None


def _run(conn: sqlite3.Connection, org_id: int, creator: sqlite3.Row, deps: IndexDeps) -> None:
    creator_id: int = creator["id"]
    has_video = bool(
        creator["youtube_channel_id"] or creator["youtube_handle"] or creator["tiktok_handle"]
    )
    has_instagram = bool(creator["instagram_handle"])
    if not (has_video or has_instagram):
        set_status(conn, creator_id, "failed", NO_HANDLE)
        return
    if not has_video:
        # Instagram only: its import file is the first phase.
        set_status(conn, creator_id, "indexing")
        ok, note = _instagram_phase(conn, org_id, creator, deps)
        set_status(conn, creator_id, "ready" if ok else "failed", note)
        return
    _run_video(conn, org_id, creator, deps)
    if has_instagram:
        _ok, note = _instagram_phase(conn, org_id, creator, deps)
        if note is not None:
            row = conn.execute(
                "SELECT index_status, index_error FROM creators WHERE id = ?", (creator_id,)
            ).fetchone()
            joined = f"{row['index_error']}; {note}" if row["index_error"] else note
            set_status(conn, creator_id, row["index_status"], joined)


def _run_video(
    conn: sqlite3.Connection, org_id: int, creator: sqlite3.Row, deps: IndexDeps
) -> None:
    creator_id: int = creator["id"]
    has_youtube = bool(creator["youtube_channel_id"] or creator["youtube_handle"])
    has_tiktok = bool(creator["tiktok_handle"])
    set_status(conn, creator_id, "indexing")
    youtube_error: str | None = None
    if has_youtube:
        try:
            _store(conn, org_id, creator_id, fetch_youtube_posts(conn, creator, deps.youtube), deps)
        except Exception as error:  # noqa: BLE001 - the reason is shown on the creator
            conn.rollback()
            youtube_error = _reason(error)
            if not has_tiktok:
                set_status(conn, creator_id, "failed", youtube_error)
                return
    if has_youtube and youtube_error is None:
        set_status(conn, creator_id, "ready")
        if has_tiktok:
            try:
                posts = fetch_tiktok_posts(creator, deps.tiktok_token, deps.http)
                _store(conn, org_id, creator_id, posts, deps)
            except Exception as error:  # noqa: BLE001 - YouTube alone is enough for ready
                conn.rollback()
                set_status(conn, creator_id, "ready", f"TikTok: {_reason(error)}")
        return
    # No YouTube, or YouTube failed: TikTok is the first phase.
    try:
        posts = fetch_tiktok_posts(creator, deps.tiktok_token, deps.http)
        _store(conn, org_id, creator_id, posts, deps)
    except Exception as error:  # noqa: BLE001
        conn.rollback()
        reason = _reason(error)
        if youtube_error is not None:
            reason = f"YouTube: {youtube_error}; TikTok: {reason}"
        set_status(conn, creator_id, "failed", reason)
        return
    set_status(conn, creator_id, "ready", f"YouTube: {youtube_error}" if youtube_error else None)


def index_creator(
    org_id: int, creator_id: int, deps: IndexDeps, profiles: ProfileBudget | None = None
) -> None:
    """Indexes one creator of the org on its own connection. The caller holds the creator's
    claim; it is released here. Never raises: anything unexpected ends in `failed`. `profiles`
    is the content-profile call budget shared by the creators of one run."""
    try:
        conn = connect()
    except Exception:  # noqa: BLE001 - nothing to record the failure in
        release(creator_id)
        return
    try:
        creator = conn.execute(
            "SELECT * FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
        ).fetchone()
        if creator is not None:
            _run(conn, org_id, creator, deps)
            _store_picture(conn, creator_id, deps)
            _estimate_audience(conn, creator_id, deps)
            _write_content_profile(conn, creator_id, profiles or ProfileBudget())
    except Exception as error:  # noqa: BLE001
        try:
            conn.rollback()
            set_status(conn, creator_id, "failed", _reason(error))
        except Exception:  # noqa: BLE001, S110 - the startup sweep is the last resort
            pass
    finally:
        conn.close()
        release(creator_id)


def _store_picture(conn: sqlite3.Connection, creator_id: int, deps: IndexDeps) -> None:
    """The creator's profile picture (#207), after the posts are saved (the YouTube step may
    have saved the channel ID). A failure is logged only: the status never changes."""
    try:
        current = conn.execute("SELECT * FROM creators WHERE id = ?", (creator_id,)).fetchone()
        ensure_picture(conn, current, deps.youtube, deps.tiktok_token, deps.http)
    except Exception:  # noqa: BLE001 - a missing picture never fails the index
        log.warning("creator %s: profile picture failed", creator_id, exc_info=True)


def _estimate_audience(conn: sqlite3.Connection, creator_id: int, deps: IndexDeps) -> None:
    """The audience step for a `ready` creator with YouTube videos. Never raises and never
    changes `index_status`: an audience failure is logged only."""
    try:
        creator = conn.execute(
            "SELECT * FROM creators WHERE id = ? AND index_status = 'ready'", (creator_id,)
        ).fetchone()
        if creator is None or deps.youtube is None:
            return
        has_videos = conn.execute(
            "SELECT 1 FROM content_items WHERE creator_id = ? AND platform = 'youtube' LIMIT 1",
            (creator_id,),
        ).fetchone()
        if has_videos is None:
            return
        [report] = index_audience(
            conn, [creator], deps.youtube, collection=comments_collection(), workers=1
        )
        if report.error:
            log.warning("audience for creator %s failed: %s", creator_id, report.error)
    except Exception:  # noqa: BLE001 - the creator stays ready
        conn.rollback()
        log.exception("audience for creator %s failed", creator_id)


def _write_content_profile(
    conn: sqlite3.Connection, creator_id: int, budget: ProfileBudget
) -> None:
    """The content profile step for a `ready` creator (#131). Never raises and never changes
    `index_status`: a model failure is logged only. The step is skipped, with a log line, once
    the run's call cap is reached or the model answered 429: `scripts.content_profiles` fills
    the creators left without a profile later."""
    if not budget.open:
        log.warning(
            "content profile for creator %s skipped: %s",
            creator_id,
            "model quota used up" if budget.quota_out else "call cap of this run reached",
        )
        return
    try:
        ready = conn.execute(
            "SELECT 1 FROM creators WHERE id = ? AND index_status = 'ready'", (creator_id,)
        ).fetchone()
        if ready is not None:
            budget.spend()
            build_content_profile(conn, creator_id)
    except LlmQuotaError:
        conn.rollback()
        budget.stop()
        log.warning(
            "content profile for creator %s: model quota used up, no more calls", creator_id
        )
    except Exception:  # noqa: BLE001 - the creator stays ready
        conn.rollback()
        log.exception("content profile for creator %s failed", creator_id)


def index_creators(org_id: int, creator_ids: Sequence[int], deps: IndexDeps) -> None:
    """Indexes the creators one after another. One already being indexed is skipped. The run
    makes at most `PROFILE_CALLS_PER_RUN` content-profile calls and none after a 429."""
    profiles = ProfileBudget()
    for creator_id in creator_ids:
        if claim(creator_id):
            index_creator(org_id, creator_id, deps, profiles)


def needs_index(conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]) -> list[int]:
    """Of the given creators of the org, in order, those not `ready` that have a YouTube or
    TikTok handle or channel."""
    wanted: list[int] = []
    for creator_id in dict.fromkeys(creator_ids):
        row = conn.execute(
            "SELECT 1 FROM creators WHERE id = ? AND org_id = ? AND index_status != 'ready'"
            " AND (youtube_channel_id IS NOT NULL OR youtube_handle IS NOT NULL"
            " OR tiktok_handle IS NOT NULL OR instagram_handle IS NOT NULL)",
            (creator_id, org_id),
        ).fetchone()
        if row:
            wanted.append(creator_id)
    return wanted


def sweep_interrupted(conn: sqlite3.Connection) -> int:
    """At startup no run is alive, so a creator left `indexing` was cut off by a restart, and
    one left `pending` with a handle was queued by the app and never reached: both become
    `failed`, to be reindexed. A `pending` creator with no handle was seeded and stays.
    Returns how many."""
    cur = conn.execute(
        "UPDATE creators SET index_status = 'failed', index_error = ?"
        " WHERE index_status = 'indexing' OR (index_status = 'pending' AND"
        " (youtube_channel_id IS NOT NULL OR youtube_handle IS NOT NULL"
        " OR tiktok_handle IS NOT NULL OR instagram_handle IS NOT NULL))",
        (RESTARTED,),
    )
    conn.commit()
    return cur.rowcount


def fail_handleless(conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]) -> None:
    """Of the given creators, a `pending` one with no handle can never be indexed: it becomes
    `failed` with the reason, so it does not stay `pending` for good."""
    for creator_id in creator_ids:
        conn.execute(
            "UPDATE creators SET index_status = 'failed', index_error = ?"
            " WHERE id = ? AND org_id = ? AND index_status = 'pending'"
            " AND youtube_channel_id IS NULL AND youtube_handle IS NULL"
            " AND tiktok_handle IS NULL AND instagram_handle IS NULL",
            (NO_HANDLE, creator_id, org_id),
        )
    conn.commit()
