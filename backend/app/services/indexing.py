"""On-demand indexing of a creator added from the app (#52): posts, metrics and Layer 1, run in
the background after the request that added it has answered.

A run has two phases. The first platform (YouTube when the creator has it, else TikTok) makes
the creator `ready`; a failure there makes it `failed` with the reason. TikTok follows as a
second phase, so a slow Apify run never holds `ready` back; its failure only leaves a
`TikTok: ...` note. A run never raises and never leaves the creator `indexing`."""

import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass

import httpx2

from app.models.db import connect
from app.services.content import IngestedPost, refresh_creator_metrics, upsert_content_items
from app.services.ingest import fetch_tiktok_posts, fetch_youtube_posts, set_status
from app.services.ledger import detect_creator
from app.services.youtube import YouTubeClient

RESTARTED = "Indexing stopped when the server restarted: press reindex"
NO_HANDLE = "No YouTube or TikTok handle"


@dataclass(frozen=True)
class IndexDeps:
    """What a background run needs from outside: the YouTube client (None without a key), the
    Apify token and an HTTP client for TikTok and cover downloads (None = a default one)."""

    youtube: YouTubeClient | None
    tiktok_token: str | None
    http: httpx2.Client | None = None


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


def _run(conn: sqlite3.Connection, org_id: int, creator: sqlite3.Row, deps: IndexDeps) -> None:
    creator_id: int = creator["id"]
    has_youtube = bool(creator["youtube_channel_id"] or creator["youtube_handle"])
    has_tiktok = bool(creator["tiktok_handle"])
    if not (has_youtube or has_tiktok):
        set_status(conn, creator_id, "failed", NO_HANDLE)
        return
    set_status(conn, creator_id, "indexing")
    try:
        if has_youtube:
            posts = fetch_youtube_posts(conn, creator, deps.youtube)
        else:
            posts = fetch_tiktok_posts(creator, deps.tiktok_token, deps.http)
        _store(conn, org_id, creator_id, posts, deps)
    except Exception as error:  # noqa: BLE001 - the reason is shown on the creator
        set_status(conn, creator_id, "failed", _reason(error))
        return
    set_status(conn, creator_id, "ready")
    if has_youtube and has_tiktok:
        try:
            posts = fetch_tiktok_posts(creator, deps.tiktok_token, deps.http)
            _store(conn, org_id, creator_id, posts, deps)
        except Exception as error:  # noqa: BLE001 - YouTube alone is enough for ready
            set_status(conn, creator_id, "ready", f"TikTok: {_reason(error)}")


def index_creator(org_id: int, creator_id: int, deps: IndexDeps) -> None:
    """Indexes one creator of the org on its own connection. The caller holds the creator's
    claim; it is released here. Never raises: anything unexpected ends in `failed`."""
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
    except Exception as error:  # noqa: BLE001
        try:
            conn.rollback()
            set_status(conn, creator_id, "failed", _reason(error))
        except Exception:  # noqa: BLE001, S110 - the startup sweep is the last resort
            pass
    finally:
        conn.close()
        release(creator_id)


def index_creators(org_id: int, creator_ids: Sequence[int], deps: IndexDeps) -> None:
    """Indexes the creators one after another. One already being indexed is skipped."""
    for creator_id in creator_ids:
        if claim(creator_id):
            index_creator(org_id, creator_id, deps)


def needs_index(conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]) -> list[int]:
    """Of the given creators of the org, in order, those not `ready` that have a YouTube or
    TikTok handle or channel."""
    wanted: list[int] = []
    for creator_id in dict.fromkeys(creator_ids):
        row = conn.execute(
            "SELECT 1 FROM creators WHERE id = ? AND org_id = ? AND index_status != 'ready'"
            " AND (youtube_channel_id IS NOT NULL OR youtube_handle IS NOT NULL"
            " OR tiktok_handle IS NOT NULL)",
            (creator_id, org_id),
        ).fetchone()
        if row:
            wanted.append(creator_id)
    return wanted


def sweep_interrupted(conn: sqlite3.Connection) -> int:
    """At startup no run is alive, so a creator left `indexing` was cut off by a restart: it
    becomes `failed`, to be reindexed. Returns how many."""
    cur = conn.execute(
        "UPDATE creators SET index_status = 'failed', index_error = ?"
        " WHERE index_status = 'indexing'",
        (RESTARTED,),
    )
    conn.commit()
    return cur.rowcount
