import json
import sqlite3
from datetime import datetime, timedelta

from app.graphs.inbound import match_creators
from app.models.schemas import CreatorCreate, Organization, RunEvent
from app.services.brand_fit import BrandFit, brand_fits
from app.services.cache import JsonValue
from app.services.content_profile import FitInput
from app.services.llm import LlmError
from app.services.orgs import add_creator
from tests.test_inbound import TODAY, add_post
from tests.test_inbound_graph import (
    collect_with,
    parsed,
    run_request,
    saved_offer,
    seed_run,
)

PROFILE = "Films comedy sketches about student life for young adults, in an ironic tone."


class FitClient:
    """Answers every call with `answer`, or raises it when it is an `LlmError`; records each
    system prompt."""

    def __init__(self, answer: dict[str, object] | LlmError) -> None:
        self.answer = answer
        self.calls: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake-strong"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append(system)
        if isinstance(self.answer, LlmError):
            raise self.answer
        return json.dumps(self.answer)


def indexed(conn: sqlite3.Connection, org_id: int, name: str) -> int:
    """An indexed creator with five posts in the week before TODAY."""
    cid = add_creator(conn, org_id, CreatorCreate(name=name))[0].id
    conn.execute(
        "UPDATE creators SET median_views_10 = 50000, comments_to_views = 0.002 WHERE id = ?",
        (cid,),
    )
    for i in range(5):
        add_post(conn, cid, datetime(2026, 12, 11, 12, 0) - timedelta(days=i))
    conn.commit()
    return cid


def match_detail(events: list[RunEvent]) -> str:
    [done] = [e for e in events if (e.step, e.status) == ("match_creators", "done")]
    return done.detail


def fit_input(name: str) -> FitInput:
    return FitInput(name, PROFILE, None, {}, None)


def fits_answer(*fits: tuple[int, str, int]) -> dict[str, object]:
    return {
        "fits": [
            {
                "creator_id": cid,
                "name": name,
                "fit": fit,
                "reason": f"Creator {cid} rates {fit} for Pepsi.",
            }
            for cid, name, fit in fits
        ]
    }


def test_fit_nine_outranks_fit_three(conn: sqlite3.Connection, org: Organization) -> None:
    alpha = indexed(conn, org.id, "Alpha")
    bravo = indexed(conn, org.id, "Bravo")
    fits = brand_fits(
        parsed(),
        {alpha: fit_input("Alpha"), bravo: fit_input("Bravo")},
        client=FitClient(fits_answer((alpha, "Alpha", 3), (bravo, "Bravo", 9))),
    )
    assert fits is not None

    result = match_creators(conn, org.id, [], TODAY, brand_fits=fits)

    # Equal elsewhere, so by name Alpha would lead: Bravo's fit 9 puts it first.
    assert [c.name for c in result.candidates] == ["Bravo", "Alpha"]
    by_name = {c.name: c for c in result.candidates}
    assert by_name["Bravo"].score_parts.brand_fit == 0.9
    assert by_name["Alpha"].score_parts.brand_fit == 0.3
    assert by_name["Bravo"].brand_fit == BrandFit(
        creator_id=bravo, name="Bravo", fit=9, reason=f"Creator {bravo} rates 9 for Pepsi."
    )


def test_invented_and_missing_ids_are_dropped() -> None:
    client = FitClient(fits_answer((1, "One", 7), (99, "Nobody", 10), (1, "One", 2)))
    fits = brand_fits(parsed(), {1: fit_input("One"), 2: fit_input("Two")}, client=client)
    assert fits is not None
    assert list(fits) == [1]  # 2 left out by the answer, 99 invented
    assert fits[1].fit == 7  # an id answered twice keeps the first
    assert len(client.calls) == 1


def test_a_shifted_id_goes_to_the_named_creator() -> None:
    # Seen on real data: ids 18, 20, 21 with no 19; the model put Costi Max's fit under 19
    # and Iorga's under nothing.
    inputs = {18: fit_input("Selly"), 20: fit_input("Iorga"), 21: fit_input("Costi Max")}
    client = FitClient(fits_answer((18, "Selly", 5), (19, "costi max", 7), (20, "Selly", 2)))
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert {cid: f.fit for cid, f in fits.items()} == {18: 5, 21: 7}  # 20 named Selly: a repeat
    assert fits[21].creator_id == 21
    assert fits[21].name == "Costi Max"


def test_a_name_matching_no_creator_keeps_the_id() -> None:
    fits = brand_fits(
        parsed(),
        {1: fit_input("Ștefan Bănică")},
        client=FitClient(fits_answer((1, "Stefan B.", 6))),
    )
    assert fits is not None
    assert fits[1].fit == 6


def test_a_name_shared_by_two_creators_needs_the_id() -> None:
    inputs = {4: fit_input("Costi Max"), 7: fit_input("Costi Max"), 9: fit_input("Other")}
    client = FitClient(fits_answer((7, "Costi Max", 8), (9, "Costi Max", 3)))
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert {cid: f.fit for cid, f in fits.items()} == {7: 8}  # 9 named Costi Max: no place


def test_no_inputs_makes_no_call() -> None:
    client = FitClient(fits_answer())
    assert brand_fits(parsed(), {}, client=client) == {}
    assert client.calls == []


def test_model_failure_returns_none() -> None:
    client = FitClient(LlmError("Claude returned 500"))
    assert brand_fits(parsed(), {1: fit_input("One")}, client=client) is None


def _profile(conn: sqlite3.Connection, ids: dict[str, int]) -> None:
    for cid in ids.values():
        conn.execute("UPDATE creators SET content_profile = ? WHERE id = ?", (PROFILE, cid))
    conn.commit()


def test_run_puts_brand_fit_and_reason_on_the_offer(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    _profile(conn, ids)
    strong = FitClient(
        fits_answer(
            (ids["Alpha"], "Alpha", 3), (ids["Bravo"], "Bravo", 9), (ids["Selly"], "Selly", 5)
        )
    )

    events = collect_with(org.id, run_request(), strong)

    offer = saved_offer(conn, org, events)
    by_id = {c.creator_id: c for c in [*offer.tier1.creators, *offer.excluded]}
    assert by_id[ids["Bravo"]].brand_fit == 9
    assert by_id[ids["Bravo"]].brand_fit_reason == f"Creator {ids['Bravo']} rates 9 for Pepsi."
    assert by_id[ids["Alpha"]].brand_fit == 3
    assert by_id[ids["Bravo"]].score_parts.brand_fit == 0.9
    assert "brand fit unavailable" not in match_detail(events)
    assert len(strong.calls) == 1  # no voice profiles: no concept call


def test_run_without_brand_fit_still_builds_an_offer(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ids = seed_run(conn, org)
    _profile(conn, ids)

    events = collect_with(org.id, run_request(), FitClient(LlmError("Claude returned 500")))

    offer = saved_offer(conn, org, events)
    creators = [*offer.tier1.creators, *offer.excluded]
    assert creators
    assert all(c.brand_fit is None and c.brand_fit_reason is None for c in creators)
    assert all(c.score_parts.brand_fit is None for c in creators)
    assert "brand fit unavailable" in match_detail(events)
