"""The production analysis as a background run (#116): saved state, partial runs, outline
types, the restart sweep and the claim."""

import asyncio
import json
import sqlite3
from typing import Any

import pytest

from app.graphs.production import PARTIAL_MARK, STEPS
from app.models.schemas import Organization, ProductionType, TypeSource
from app.services import analysis_runs
from app.services.analysis_runs import (
    RESTARTED,
    begin,
    claim,
    run_production,
    sweep_interrupted_runs,
)
from app.services.cache import JsonValue
from app.services.llm import LlmError
from app.services.productions import create_production, get_production, run_state
from app.services.slots import production_slots
from tests.production_fixtures import TODAY
from tests.test_production_graph import FOOD, SCRIPT_A, SCRIPT_B, BatchFake, segments

UNSAFE = {5: "Drunk driving"}
MEDIA = "http://testserver/"


@pytest.fixture(autouse=True)
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.graphs.production.RETRY_DELAY_S", 0.0)


def add(
    conn: sqlite3.Connection,
    org: Organization,
    text: str = SCRIPT_A,
    *,
    type: ProductionType = "film",
    type_source: TypeSource = "detected",
) -> int:
    return create_production(
        conn,
        org.id,
        title="Weekend la mare",
        type=type,
        budget_eur=None,
        entity_id=None,
        cast=[],
        raw_text=text,
        type_source=type_source,
        analyzing=True,
    )


def run(org: Organization, production_id: int, fake: Any) -> None:
    assert claim(production_id)
    asyncio.run(
        run_production(
            org.id, production_id, client=fake, strong=fake, today=TODAY, media_base=MEDIA
        )
    )


def row(conn: sqlite3.Connection, production_id: int) -> sqlite3.Row:
    found: sqlite3.Row = conn.execute(
        "SELECT * FROM productions WHERE id = ?", (production_id,)
    ).fetchone()
    return found


class OutlineFake(BatchFake):
    """Splits script B into its six segments, naming `production_type`; answers the batches
    as `BatchFake` does."""

    def __init__(self, production_type: str) -> None:
        super().__init__([])
        self.production_type = production_type

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if user == SCRIPT_B:
            if "production_type" in str(schema):  # the type call
                return json.dumps({"production_type": self.production_type})
            return segments([1, 2, 3, 4, 5, 6])
        return super().generate(system, user, schema)


def test_a_run_saves_each_step_and_ends_ready(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org)
    run(org, pid, BatchFake([FOOD], unsafe=UNSAFE))
    state = run_state(row(conn, pid))
    assert state.status == "ready" and state.error is None
    assert [e.step for e in state.events] == list(STEPS)
    assert all(e.status == "done" for e in state.events)
    assert all(e.result_id is None or e.result_id == pid for e in state.events)
    [slot] = production_slots(conn, pid, MEDIA)
    assert (slot.scene_number, slot.category) == (1, "food_delivery")


def test_a_failed_step_ends_failed_with_the_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org)
    failing = BatchFake([FOOD], unsafe=UNSAFE)
    failing.fail_calls = 100
    run(org, pid, failing)
    state = run_state(row(conn, pid))
    assert state.status == "failed"
    assert state.error and "every batch" in state.error
    last = state.events[-1]
    assert (last.step, last.status) == ("detect_opportunities", "error")
    assert production_slots(conn, pid, MEDIA) == []


def test_a_partial_run_is_ready_with_a_warning(conn: sqlite3.Connection, org: Organization) -> None:
    class LastBatchFails(BatchFake):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            if user.startswith("SCENE 5:"):
                raise LlmError("Gemini returned 500")
            return super().generate(system, user, schema)

    pid = add(conn, org)
    run(org, pid, LastBatchFails([FOOD], unsafe=UNSAFE))
    state = run_state(row(conn, pid))
    assert state.status == "ready"
    assert state.error is not None and state.error.startswith(PARTIAL_MARK)
    assert "scenes 5, 6, 7" in state.error
    [slot] = production_slots(conn, pid, MEDIA)
    assert slot.scene_number == 1


def test_two_runs_do_not_mix_their_events(conn: sqlite3.Connection, org: Organization) -> None:
    first = add(conn, org)
    second = add(conn, org, SCRIPT_B, type="youtube_show", type_source="pending")
    assert claim(first) and claim(second)

    async def both() -> None:
        await asyncio.gather(
            run_production(
                org.id,
                first,
                client=BatchFake([FOOD], unsafe=UNSAFE),
                strong=None,
                today=TODAY,
                media_base=MEDIA,
            ),
            run_production(
                org.id,
                second,
                client=OutlineFake("youtube_show"),
                strong=None,
                today=TODAY,
                media_base=MEDIA,
            ),
        )

    asyncio.run(both())
    a, b = run_state(row(conn, first)), run_state(row(conn, second))
    assert a.status == b.status == "ready"
    assert [e.step for e in a.events] == [e.step for e in b.events] == list(STEPS)
    assert a.events[0].detail == "7 scenes"
    assert b.events[0].detail == "6 scenes"


def test_an_outline_gets_its_type_from_the_split(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, SCRIPT_B, type="youtube_show", type_source="pending")
    run(org, pid, OutlineFake("music_video"))
    production = get_production(conn, org.id, pid)
    assert production is not None
    assert (production.type, production.type_source) == ("music_video", "detected")
    assert production.run.status == "ready"


def test_a_type_set_by_hand_is_not_replaced(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org, SCRIPT_B, type="youtube_show", type_source="user")
    run(org, pid, OutlineFake("music_video"))
    production = get_production(conn, org.id, pid)
    assert production is not None
    assert (production.type, production.type_source) == ("youtube_show", "user")


def test_the_sweep_fails_what_a_restart_cut_off(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cut = add(conn, org)
    ready = add(conn, org)
    failed = add(conn, org)
    conn.execute(
        "UPDATE productions SET analysis_status = 'ready', scenes_json = '[]' WHERE id = ?",
        (ready,),
    )
    conn.execute(
        "UPDATE productions SET analysis_status = 'failed', analysis_error = 'boom' WHERE id = ?",
        (failed,),
    )
    conn.commit()
    assert sweep_interrupted_runs(conn) == 1
    assert (row(conn, cut)["analysis_status"], row(conn, cut)["analysis_error"]) == (
        "failed",
        RESTARTED,
    )
    assert row(conn, ready)["analysis_status"] == "ready"
    assert row(conn, failed)["analysis_error"] == "boom"


def test_a_cut_off_run_can_run_again(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org)
    sweep_interrupted_runs(conn)
    begin(conn, pid)
    assert run_state(row(conn, pid)).status == "analyzing"
    run(org, pid, BatchFake([FOOD], unsafe=UNSAFE))
    assert run_state(row(conn, pid)).status == "ready"


def test_the_runner_releases_its_claim_even_when_it_fails(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> Any:
        raise RuntimeError("graph exploded")

    monkeypatch.setattr(analysis_runs, "run_analyze", broken)
    pid = add(conn, org)
    run(org, pid, BatchFake([FOOD]))
    assert (row(conn, pid)["analysis_status"], row(conn, pid)["analysis_error"]) == (
        "failed",
        "graph exploded",
    )
    assert claim(pid)  # released: a new run can start
    analysis_runs.release(pid)


def test_a_second_claim_is_refused_until_released() -> None:
    assert claim(424242)
    assert not claim(424242)
    analysis_runs.release(424242)
    assert claim(424242)
    analysis_runs.release(424242)


def test_begin_clears_the_last_run(conn: sqlite3.Connection, org: Organization) -> None:
    pid = add(conn, org)
    conn.execute(
        "UPDATE productions SET analysis_status = 'failed', analysis_error = 'boom',"
        " analysis_events_json = ? WHERE id = ?",
        (json.dumps([{"step": "split_scenes", "status": "error", "detail": "boom"}]), pid),
    )
    conn.commit()
    begin(conn, pid)
    state = run_state(row(conn, pid))
    assert (state.status, state.events, state.error) == ("analyzing", [], None)
    assert state.started_at is not None


class FailingTypeFake(OutlineFake):
    """Splits the outline but the type call fails."""

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if user == SCRIPT_B and "production_type" in str(schema):
            raise LlmError("Gemini returned 500")
        return super().generate(system, user, schema)


def test_an_outline_keeps_its_guess_when_the_type_call_fails(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = add(conn, org, SCRIPT_B, type="youtube_show", type_source="pending")
    run(org, pid, FailingTypeFake("music_video"))
    production = get_production(conn, org.id, pid)
    assert production is not None
    assert (production.type, production.type_source) == ("youtube_show", "pending")
    assert production.run.status == "ready"
