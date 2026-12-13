import json
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.graphs import inbound
from app.graphs.inbound import match_creators, parse_brief
from app.models.schemas import CreatorCreate, Organization, RunEvent
from app.services import cache
from app.services.brand_fit import BrandFit, brand_fits
from app.services.cache import JsonValue
from app.services.content_profile import FitInput
from app.services.llm import LlmError, call_llm
from app.services.orgs import add_creator
from tests.test_inbound import TODAY, FakeClient, Unreachable, add_post
from tests.test_inbound_graph import (
    collect_with,
    parsed,
    run_request,
    saved_offer,
    seed_run,
)


@pytest.fixture(autouse=True)
def private_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The LLM cache goes to a temp directory, never to the shared data/."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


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


class ScriptedFits:
    """Answers each call with the next of `answers`, the last one again after that."""

    def __init__(self, *answers: dict[str, object]) -> None:
        self.answers = list(answers)
        self.calls: list[str] = []

    @property
    def model_id(self) -> str:
        return "scripted-strong"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append(user)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return json.dumps(answer)


class SlowFits:
    """Blocks until `release` is set, then answers like `FitClient`."""

    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = answer
        self.release = threading.Event()
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "slow-strong"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls += 1
        self.release.wait(10)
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
    assert len(client.calls) == 2  # partial: asked again, still partial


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


def test_a_name_matching_nobody_is_dropped_never_placed_by_its_id() -> None:
    # id 20 is Iorga, but the model wrote "Costi Maxx": no creator has that name, so the fit
    # (and its football reason) is not placed on Iorga.
    inputs = {18: fit_input("Costi Max"), 20: fit_input("Iorga")}
    client = FitClient(fits_answer((18, "Costi Max", 8), (20, "Costi Maxx", 6)))
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert {cid: f.fit for cid, f in fits.items()} == {18: 8}


def test_a_hallucinated_name_is_dropped() -> None:
    fits = brand_fits(
        parsed(),
        {1: fit_input("Ștefan Bănică")},
        client=FitClient(fits_answer((1, "Someone Else", 6))),
    )
    assert fits == {}


def test_a_duplicate_name_keeps_the_first_and_asks_again() -> None:
    inputs = {1: fit_input("Alpha"), 2: fit_input("Bravo")}
    client = ScriptedFits(
        fits_answer((1, "Alpha", 4), (2, "Bravo", 8), (1, "Alpha", 9)),
        fits_answer((1, "Alpha", 4), (2, "Bravo", 8)),
    )
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert {cid: f.fit for cid, f in fits.items()} == {1: 4, 2: 8}
    assert len(client.calls) == 2  # "answered twice" was rejected, then the corrected answer


def test_a_name_shared_by_two_creators_needs_the_id() -> None:
    inputs = {4: fit_input("Costi Max"), 7: fit_input("Costi Max"), 9: fit_input("Other")}
    client = FitClient(fits_answer((7, "Costi Max", 8), (9, "Costi Max", 3)))
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert {cid: f.fit for cid, f in fits.items()} == {7: 8}  # 9 named Costi Max: no place


def test_a_partial_answer_is_retried_and_only_the_complete_one_is_cached() -> None:
    inputs = {1: fit_input("Alpha"), 2: fit_input("Bravo")}
    client = ScriptedFits(
        fits_answer((1, "Alpha", 4)), fits_answer((1, "Alpha", 4), (2, "Bravo", 8))
    )
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None and {c: f.fit for c, f in fits.items()} == {1: 4, 2: 8}
    assert "Bravo" in client.calls[1]
    assert len(client.calls) == 2

    again = brand_fits(parsed(), inputs, client=client)  # served from the cache
    assert again == fits
    assert len(client.calls) == 2


def test_an_answer_that_stays_partial_is_not_cached() -> None:
    inputs = {1: fit_input("Alpha"), 2: fit_input("Bravo")}
    client = FitClient(fits_answer((1, "Alpha", 4)))
    fits = brand_fits(parsed(), inputs, client=client)
    assert fits is not None
    assert list(fits) == [1]  # Bravo is unknown, never guessed
    assert len(client.calls) == 2

    brand_fits(parsed(), inputs, client=client)
    assert len(client.calls) == 4  # asked again: the partial answer was not cached


def test_the_check_rejects_a_fit_outside_one_to_ten() -> None:
    client = FitClient(fits_answer((1, "Alpha", 11)))
    assert brand_fits(parsed(), {1: fit_input("Alpha")}, client=client) is None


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


def test_a_slow_brand_fit_call_leaves_every_fit_unknown() -> None:
    slow = SlowFits(fits_answer((1, "Alpha", 4)))
    try:
        fits = brand_fits(parsed(), {1: fit_input("Alpha")}, client=slow, timeout_s=0.2)
    finally:
        slow.release.set()
    assert fits is None
    assert slow.calls == 1


def test_no_time_left_makes_no_call() -> None:
    client = FitClient(fits_answer((1, "Alpha", 4)))
    assert brand_fits(parsed(), {1: fit_input("Alpha")}, client=client, timeout_s=0) is None
    assert client.calls == []


def test_a_fast_call_within_its_deadline_answers() -> None:
    client = FitClient(fits_answer((1, "Alpha", 4)))
    fits = brand_fits(parsed(), {1: fit_input("Alpha")}, client=client, timeout_s=5)
    assert fits is not None and fits[1].fit == 4


def test_a_run_goes_on_when_brand_fit_times_out(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = seed_run(conn, org)
    _profile(conn, ids)
    monkeypatch.setattr(inbound, "BRAND_FIT_BUDGET_S", 0.2)
    slow = SlowFits(fits_answer((ids["Alpha"], "Alpha", 9)))
    try:
        events = collect_with(org.id, run_request(), slow)
    finally:
        slow.release.set()

    offer = saved_offer(conn, org, events)
    assert offer.tier1.creators
    assert all(c.brand_fit is None for c in [*offer.tier1.creators, *offer.excluded])
    assert "brand fit unavailable" in match_detail(events)


def test_an_unjudged_creator_scores_a_neutral_brand_fit_and_shows_unknown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    # Alpha is judged 3/10; Bravo (no content profile) was never judged. Equal elsewhere. Bravo
    # scores a neutral brand fit, so it is no better than "average" on the missing 0.35 part, and
    # its parts still say unknown.
    alpha = indexed(conn, org.id, "Alpha")
    bravo = indexed(conn, org.id, "Bravo")
    judged = brand_fits(
        parsed(),
        {alpha: fit_input("Alpha")},
        client=FitClient(fits_answer((alpha, "Alpha", 3))),
    )
    assert judged is not None

    result = match_creators(conn, org.id, [], TODAY, brand_fits=judged)

    by_name = {c.name: c for c in result.candidates}
    assert by_name["Bravo"].score_parts.brand_fit is None  # unknown, never shown as a number
    assert by_name["Alpha"].score_parts.brand_fit == 0.3
    neutral = match_creators(conn, org.id, [], TODAY, brand_fits={})  # judge unavailable
    plain = {c.name: c.match_score for c in neutral.candidates}
    # Without brand fit anywhere the two tie; with it, Bravo sits at the neutral 0.5 against
    # Alpha's 0.3, and the score is scaled over all five parts.
    assert plain["Alpha"] == plain["Bravo"]
    assert by_name["Bravo"].match_score > by_name["Alpha"].match_score
    other = match_creators(
        conn,
        org.id,
        [],
        TODAY,
        brand_fits={
            bravo: BrandFit(creator_id=bravo, name="Bravo", fit=9, reason="A natural home here.")
        },
    )
    best = {c.name: c.match_score for c in other.candidates}
    assert best["Bravo"] > best["Alpha"]  # a creator rated 9 outranks the unjudged one


def test_demo_mode_replays_a_brief_parse_cached_before_creators_wanted(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "Pepsi, 40000 EUR, 13-17 and 18-24 in RO"
    brief: dict[str, object] = {
        "brand": "Pepsi",
        "category": "soft_drinks",
        "budget_eur": 40000,
        "target_age_bands": ["13-17", "18-24"],
        "target_countries": ["RO"],
        "objectives": [],
        "mandatory_messages": [],
        "exclusions": [],
        "timeline": None,
    }
    # The cache as it was warmed before #131: the old prompt and the old schema.
    model = FakeClient(brief)
    warm = call_llm(
        "parse_brief",
        text,
        inbound.LegacyBrief,
        client=model,
        variables={"categories": "(none)"},
        prompt_file="parse_brief_legacy",
    )
    assert "creators_wanted" not in warm.model_dump()
    monkeypatch.setenv("DEMO_MODE", "1")

    got = parse_brief(conn, org.id, text, client=model)

    assert (got.brand, got.budget_eur, got.creators_wanted) == ("Pepsi", 40000, None)
    assert len(model.calls) == 1  # the warm-up only: the replay made no call


_PEPSI = "Pepsi, 40000 EUR, 13-17 and 18-24 in RO"
_OLD_BRIEF: dict[str, object] = {
    "brand": "Pepsi",
    "category": "soft_drinks",
    "budget_eur": 40000,
    "target_age_bands": ["13-17", "18-24"],
    "target_countries": ["RO"],
    "objectives": [],
    "mandatory_messages": [],
    "exclusions": [],
    "timeline": None,
}


def test_the_older_requests_keep_the_fields_they_were_cached_with() -> None:
    """#131 Part G added `objective_stage`: neither older schema may gain it, or its cache key
    changes and every parse cached before misses."""
    legacy = list(inbound.LegacyBrief.model_json_schema()["properties"])
    assert legacy == list(_OLD_BRIEF)
    v169 = list(inbound.V169Brief.model_json_schema()["properties"])
    assert v169 == [*_OLD_BRIEF, "creators_wanted"]


@pytest.mark.parametrize(
    ("schema", "prompt_file", "extra"),
    [
        (inbound.V169Brief, "parse_brief_v169", {"creators_wanted": 5}),
        (inbound.LegacyBrief, "parse_brief_legacy", {}),
    ],
)
def test_demo_mode_replays_a_brief_parse_cached_before_the_stage(
    conn: sqlite3.Connection,
    org: Organization,
    monkeypatch: pytest.MonkeyPatch,
    schema: type[BaseModel],
    prompt_file: str,
    extra: dict[str, object],
) -> None:
    model = FakeClient({**_OLD_BRIEF, **extra})
    call_llm(
        "parse_brief",
        _PEPSI,
        schema,
        client=model,
        variables={"categories": "(none)"},
        prompt_file=prompt_file,
    )
    monkeypatch.setenv("DEMO_MODE", "1")

    got = parse_brief(conn, org.id, _PEPSI, client=model)

    assert (got.brand, got.budget_eur, got.objective_stage) == ("Pepsi", 40000, None)
    assert got.creators_wanted == extra.get("creators_wanted")
    assert len(model.calls) == 1  # the warm-up only: the replay made no call


def test_demo_mode_without_any_cached_parse_still_misses(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    with pytest.raises(cache.CacheMissError):
        parse_brief(conn, org.id, "never cached", client=Unreachable())


def test_demo_mode_run_completes_with_brand_fit_unknown(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = seed_run(conn, org)
    _profile(conn, ids)
    monkeypatch.setenv("DEMO_MODE", "1")

    events = collect_with(org.id, run_request(), Unreachable())

    offer = saved_offer(conn, org, events)  # the run finished and saved its offer
    assert offer.tier1.creators
    assert all(c.brand_fit is None for c in [*offer.tier1.creators, *offer.excluded])
    assert "brand fit unavailable" in match_detail(events)


def test_one_over_long_reason_is_trimmed_and_keeps_the_other_fits() -> None:
    long_reason = "Natural home for this brand, " + "with a very loyal audience " * 10
    answer = fits_answer((1, "Alpha", 4), (2, "Bravo", 8))
    answer["fits"][1]["reason"] = long_reason  # type: ignore[index]
    client = FitClient(answer)

    fits = brand_fits(parsed(), {1: fit_input("Alpha"), 2: fit_input("Bravo")}, client=client)

    assert fits is not None and {c: f.fit for c, f in fits.items()} == {1: 4, 2: 8}
    assert len(fits[2].reason) <= 160 and fits[2].reason.endswith("…")
    assert len(client.calls) == 1  # no retry for a long reason
