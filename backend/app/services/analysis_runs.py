"""A production's analysis as a background run (#116): the upload or a change starts it after
the request has answered, and each step event is saved in the production's row, so the run
survives the page that started it. Pages read the state by polling, as for creator indexing
(`services/indexing.py`).

A run ends `ready` after its last step; `ready` with a warning in `analysis_error` when the
slots were saved but some scenes not checked; `failed` with the reason otherwise. A run never
raises and never leaves the production `analyzing`; a server restart does, and the startup
sweep turns those rows `failed`."""

import logging
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, date, datetime

from pydantic import TypeAdapter

from app.graphs.production import ANALYZE_TIMEOUT_S, is_partial, run_analyze
from app.models.db import connect
from app.models.schemas import RunEvent
from app.services.llm import ModelClient

log = logging.getLogger(__name__)

RESTARTED = "The analysis stopped when the server restarted: run it again"
STALLED = "The analysis never finished: run it again"
STALL_AFTER_S = ANALYZE_TIMEOUT_S + 60  # a run past its timeout and a grace period is dead

_EVENTS = TypeAdapter(list[RunEvent])
_running: set[int] = set()
_lock = threading.Lock()


def claim(production_id: int) -> bool:
    """Marks the production as being analyzed in this process. False if it already is."""
    with _lock:
        if production_id in _running:
            return False
        _running.add(production_id)
        return True


def release(production_id: int) -> None:
    with _lock:
        _running.discard(production_id)


def begin(conn: sqlite3.Connection, production_id: int, refresh_approved: bool = False) -> None:
    """The production starts a run: `analyzing`, no events, no error, started now.
    `refresh_approved` is kept with the run, so a Retry after a failure runs it the same way."""
    conn.execute(
        "UPDATE productions SET analysis_status = 'analyzing', analysis_events_json = '[]',"
        " analysis_error = NULL, analysis_started_at = ?, analysis_refresh = ? WHERE id = ?",
        (datetime.now(UTC).isoformat(), int(refresh_approved), production_id),
    )
    conn.commit()


def refresh_pending(conn: sqlite3.Connection, production_id: int) -> bool:
    """True when the last run was a cast or type re-run that did not finish `ready`."""
    row = conn.execute(
        "SELECT analysis_refresh FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    return bool(row and row["analysis_refresh"])


def fail(conn: sqlite3.Connection, production_id: int, reason: str) -> None:
    """Ends an `analyzing` run as `failed` and frees its claim; a finished row is left alone."""
    conn.execute(
        "UPDATE productions SET analysis_status = 'failed', analysis_error = ?"
        " WHERE id = ? AND analysis_status = 'analyzing'",
        (reason, production_id),
    )
    conn.commit()
    release(production_id)


def fail_stalled(conn: sqlite3.Connection, production_id: int | None = None) -> int:
    """Watchdog: a production `analyzing` for longer than a run can last (its background task
    never started, or died with the claim held) becomes `failed` and its claim is freed, so
    Retry, Remove and a type or cast change work again. Returns how many."""
    sql = "SELECT id, analysis_started_at FROM productions WHERE analysis_status = 'analyzing'"
    args: tuple[int, ...] = ()
    if production_id is not None:
        sql += " AND id = ?"
        args = (production_id,)
    now = datetime.now(UTC)
    stalled = 0
    for row in conn.execute(sql, args).fetchall():
        started = row["analysis_started_at"]
        if started is None:
            continue
        age = (now - datetime.fromisoformat(started)).total_seconds()
        if age > STALL_AFTER_S:
            fail(conn, row["id"], STALLED)
            stalled += 1
    return stalled


def is_busy(conn: sqlite3.Connection, production_id: int) -> bool:
    """True while a run of the production is going: the lock a run holds, or `analyzing` in
    its row. Publishing and slot edits wait for it."""
    fail_stalled(conn, production_id)
    with _lock:
        if production_id in _running:
            return True
    row = conn.execute(
        "SELECT analysis_status FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    return bool(row and row["analysis_status"] == "analyzing")


def _save_event(conn: sqlite3.Connection, production_id: int, event: RunEvent) -> None:
    """Upserts the event by step: a step keeps its place and shows its latest status."""
    row = conn.execute(
        "SELECT analysis_events_json FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    if row is None:
        return
    events = _EVENTS.validate_json(row["analysis_events_json"] or "[]")
    plain = RunEvent(
        step=event.step, status=event.status, detail=event.detail, result_id=event.result_id
    )
    for i, saved in enumerate(events):
        if saved.step == plain.step:
            events[i] = plain
            break
    else:
        events.append(plain)
    conn.execute(
        "UPDATE productions SET analysis_events_json = ? WHERE id = ?",
        (_EVENTS.dump_json(events).decode("utf-8"), production_id),
    )
    conn.commit()


def _finish(conn: sqlite3.Connection, production_id: int, status: str, error: str | None) -> None:
    # A run that ends `ready` has done its refresh; a failed one keeps the flag for Retry.
    conn.execute(
        "UPDATE productions SET analysis_status = ?, analysis_error = ?,"
        " analysis_refresh = CASE WHEN ? = 'ready' THEN 0 ELSE analysis_refresh END WHERE id = ?",
        (status, error, status, production_id),
    )
    conn.commit()


async def run_production(
    org_id: int,
    production_id: int,
    *,
    client: ModelClient | None,
    strong: ModelClient | None,
    today: date,
    media_base: str,
    refresh_approved: bool = False,
) -> None:
    """Runs the analysis of the org's production and saves each event on a connection of its
    own. The caller holds the production's claim and has called `begin`; the claim is
    released here. Never raises: anything unexpected ends in `failed` with its message."""
    try:
        with closing(connect()) as conn:
            try:
                last: RunEvent | None = None
                async for event in run_analyze(
                    org_id,
                    production_id,
                    client=client,
                    strong=strong,
                    today=today,
                    media_base=media_base,
                    refresh_approved=refresh_approved,
                ):
                    _save_event(conn, production_id, event)
                    last = event
                if last is None:
                    _finish(conn, production_id, "failed", "The analysis ended without a step")
                elif last.status == "done":
                    _finish(conn, production_id, "ready", None)
                elif is_partial(last):
                    _finish(conn, production_id, "ready", last.detail)
                else:
                    _finish(conn, production_id, "failed", last.detail)
            except Exception as error:  # noqa: BLE001 - the reason is shown on the row
                log.exception("analysis of production %s failed", production_id)
                conn.rollback()
                _finish(conn, production_id, "failed", str(error) or type(error).__name__)
    except Exception:  # noqa: BLE001 - nothing to record it in: the startup sweep is the last resort
        log.exception("analysis of production %s could not be recorded", production_id)
    finally:
        release(production_id)


def sweep_interrupted_runs(conn: sqlite3.Connection) -> int:
    """At startup no run is alive, so a production left `analyzing` was cut off by a restart:
    it becomes `failed` with `RESTARTED`. Returns how many."""
    cur = conn.execute(
        "UPDATE productions SET analysis_status = 'failed', analysis_error = ?"
        " WHERE analysis_status = 'analyzing'",
        (RESTARTED,),
    )
    conn.commit()
    return cur.rowcount
