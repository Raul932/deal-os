import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.models.schemas import CreatorCreate, InVoiceConcept, Organization, ParsedBrief
from app.services.cache import JsonValue
from app.services.concepts import (
    CONCEPTS_PER_CREATOR,
    concepts_for,
    generate_concepts,
    has_figure,
    valid_concepts,
)
from app.services.llm import LlmConfigError
from app.services.orgs import add_creator
from app.services.voice import VoiceSnippet


@pytest.fixture(autouse=True)
def private_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The LLM cache goes to a temp directory, never to the shared data/."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))


BRIEF = ParsedBrief(
    brand="Pepsi",
    category="soft_drinks",
    target_age_bands=["18-24"],
    target_countries=["RO"],
    objectives=["Summer launch of Pepsi Max"],
    mandatory_messages=["Pepsi Max, zero sugar"],
    exclusions=["alcohol"],
)


def concept(quoted: str, title: str = "Blind taste test", **fields: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "title": title,
        "hook": "Pot să ghicesc care e cea fără zahăr?",
        "format": "YouTube Short, 45 s",
        "beats": ["Blind test with friends", "Reveal Pepsi Max", "Call to action"],
        "quoted_snippet_id": quoted,
    }
    return base | fields


def snippet_ids_in(schema: JsonValue) -> list[str]:
    """The allowed `quoted_snippet_id` values: the enum the per-creator schema carries."""
    if isinstance(schema, dict):
        if "enum" in schema and all(
            isinstance(v, str) and v.startswith("snippet-")
            for v in schema["enum"] or []  # type: ignore[union-attr]
        ):
            return [str(v) for v in schema["enum"]]  # type: ignore[union-attr]
        for value in schema.values():
            found = snippet_ids_in(value)
            if found:
                return found
    if isinstance(schema, list):
        for value in schema:
            found = snippet_ids_in(value)
            if found:
                return found
    return []


class ConceptClient:
    """Answers each creator with 3 concepts that quote that creator's first allowed snippet;
    `answer` can override the concepts (called with the allowed IDs and the call number)."""

    def __init__(
        self,
        answer: Callable[[list[str], int], list[dict[str, Any]]] | None = None,
        before: Callable[[str], None] | None = None,
    ) -> None:
        self.answer = answer
        self.before = before
        self.calls: list[str] = []
        self.lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return "fake-strong"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        with self.lock:
            self.calls.append(system)
            n = len(self.calls)
        if self.before is not None:
            self.before(system)
        ids = snippet_ids_in(schema)
        if self.answer is not None:
            return json.dumps({"concepts": self.answer(ids, n)})
        return json.dumps({"concepts": [concept(ids[0], f"Idea {w}") for w in "ABC"]})


def snippets(creator_id: int, n: int = 3) -> list[VoiceSnippet]:
    return [
        VoiceSnippet(f"snippet-{creator_id}-{i}", creator_id, 1, 30 * i, f"vorba {i}")
        for i in range(1, n + 1)
    ]


# --- rejection -------------------------------------------------------------------------------


def test_concept_with_unknown_snippet_is_rejected() -> None:
    mine = {"snippet-2-1", "snippet-2-2"}
    made_up = InVoiceConcept.model_validate(concept("snippet-9-1"))
    foreign = InVoiceConcept.model_validate(concept("snippet-3-1"))  # another creator's real id
    kept = InVoiceConcept.model_validate(concept("snippet-2-2"))
    assert valid_concepts([made_up, foreign, kept], mine) == [kept]


@pytest.mark.parametrize(
    "text",
    [
        "doar 49 lei",
        "€500",
        "1.500 lei",
        "20 de lei",
        "Doar 20 de lei pe doză!",
        "49,99 de lei",
        "20 euros",
        "50 dolari",
        "1,5 mii lei",
        "o mie de lei",
        "cinci sute de euro",
        "reducere 20%",
        "20% discount",
        "Top 3 momente",
        "2 milioane de vizualizări",
        "1M views",
        "+50% engagement",
        "Pepsi pentru zece fani",
        "price 20",
        "$15 off",
    ],
)
def test_has_figure_flags_prices_numbers_and_percentages(text: str) -> None:
    assert has_figure(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Costi Max: top faze",
        "Costi reacționează la reclame Pepsi",
        "Costum de scenă",
        "Costume party",
        "Pretty good tips",
        "Pretend for a while",
        "Europa",
        "leii din parc",
        "Pot să ghicesc care e cea fără zahăr?",
        "Spune-mi mie, noua colecție",
        "No one knows",
    ],
)
def test_has_figure_passes_ordinary_words(text: str) -> None:
    assert has_figure(text) is False


def test_has_figure_ignores_the_brand_and_a_video_length_in_format() -> None:
    assert has_figure("7UP challenge", brand="7up") is False
    assert has_figure("7UP challenge") is True
    assert has_figure("YouTube Short, 45 s", duration_ok=True) is False
    assert has_figure("YouTube Short, 45 s") is True
    assert has_figure("Reel, 20 lei", duration_ok=True) is True


def test_concept_with_a_figure_in_any_field_is_rejected() -> None:
    ids = {"snippet-2-1"}
    cases: tuple[tuple[str, object], ...] = (
        ("title", "Pepsi la 5 lei"),
        ("hook", "Doar €2 azi"),
        ("format", "Reel, price 10"),
        ("format", "Reel, 20% off"),
        ("beats", ["Intro", "Costă 5 lei", "Outro"]),
        ("beats", ["Intro", "2 milioane de fani aleg Pepsi", "Outro"]),
    )
    for field, value in cases:
        priced = InVoiceConcept.model_validate(concept("snippet-2-1") | {field: value})
        assert valid_concepts([priced], ids) == [], (field, value)


def test_a_concept_naming_costi_next_to_a_word_is_kept() -> None:
    ok = InVoiceConcept.model_validate(concept("snippet-2-1", "Costi reacționează la reclame"))
    assert valid_concepts([ok], {"snippet-2-1"}) == [ok]


# --- one creator -----------------------------------------------------------------------------


def test_concepts_for_returns_three_valid() -> None:
    client = ConceptClient()
    got = concepts_for("Selly", "Pepsi", BRIEF, snippets(2), client=client)
    assert len(got) == CONCEPTS_PER_CREATOR == 3
    assert all(c.quoted_snippet_id == "snippet-2-1" for c in got)
    system = client.calls[0]
    assert "Selly" in system and "Pepsi" in system
    assert "snippet-2-3: vorba 3" in system
    assert "Pepsi Max, zero sugar" in system  # mandatory message reaches the model


def test_concepts_for_retries_on_price_then_valid() -> None:
    def answer(ids: list[str], n: int) -> list[dict[str, Any]]:
        title = "Pepsi la 5 lei" if n == 1 else "Blind taste test"
        return [concept(ids[0], title) for _ in range(3)]

    client = ConceptClient(answer)
    got = concepts_for("Selly", "Pepsi", BRIEF, snippets(2), client=client)
    assert [c.title for c in got] == ["Blind taste test"] * 3
    assert len(client.calls) == 2


def test_concepts_for_retries_on_unknown_snippet() -> None:
    def answer(ids: list[str], n: int) -> list[dict[str, Any]]:
        return [concept("snippet-9-9" if n == 1 else ids[1]) for _ in range(3)]

    client = ConceptClient(answer)
    got = concepts_for("Selly", "Pepsi", BRIEF, snippets(2), client=client)
    assert {c.quoted_snippet_id for c in got} == {"snippet-2-2"}
    assert len(client.calls) == 2


# --- many creators ---------------------------------------------------------------------------


def creators(conn: sqlite3.Connection, org_id: int, *names: str) -> list[tuple[int, str]]:
    return [(add_creator(conn, org_id, CreatorCreate(name=n))[0].id, n) for n in names]


def store(conn: sqlite3.Connection, items: list[VoiceSnippet]) -> None:
    for s in items:
        item = conn.execute(
            "INSERT INTO content_items (creator_id, platform, external_id, url)"
            " VALUES (?, 'youtube', ?, ?)",
            (s.creator_id, s.id, f"https://youtu.be/{s.id}"),
        ).lastrowid
        conn.execute(
            "INSERT INTO voice_snippets (id, creator_id, content_item_id, start_sec, text, rank)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (s.id, s.creator_id, item, s.start_sec, s.text, int(s.id.rsplit("-", 1)[1])),
        )
    conn.commit()


def test_generate_concepts_runs_in_parallel(conn: sqlite3.Connection, org: Organization) -> None:
    picked = creators(conn, org.id, "Alpha", "Bravo")
    for cid, _ in picked:
        store(conn, snippets(cid))
    barrier = threading.Barrier(2, timeout=2)

    def both_in_flight(_: str) -> None:  # passes only when the two calls overlap
        barrier.wait()

    client = ConceptClient(before=both_in_flight)

    got, notes = generate_concepts(conn, org.id, picked, "Pepsi", BRIEF, client=client)

    assert notes == []
    for cid, _ in picked:
        assert [c.quoted_snippet_id for c in got[cid]] == [f"snippet-{cid}-1"] * 3


def test_generate_concepts_one_failure_does_not_stop_others(
    conn: sqlite3.Connection, org: Organization
) -> None:
    picked = creators(conn, org.id, "Alpha", "Bravo")
    for cid, _ in picked:
        store(conn, snippets(cid))

    def before(system: str) -> None:
        if "Alpha" in system:
            raise LlmConfigError("ANTHROPIC_API_KEY is not set")

    got, notes = generate_concepts(
        conn, org.id, picked, "Pepsi", BRIEF, client=ConceptClient(before=before)
    )

    alpha, bravo = (cid for cid, _ in picked)
    assert got[alpha] == []
    assert len(got[bravo]) == 3
    assert notes == ["Alpha: ANTHROPIC_API_KEY is not set"]


def test_generate_concepts_skips_creators_without_a_profile(
    conn: sqlite3.Connection, org: Organization
) -> None:
    picked = creators(conn, org.id, "Alpha", "Silent")
    store(conn, snippets(picked[0][0]))
    client = ConceptClient()
    got, notes = generate_concepts(conn, org.id, picked, "Pepsi", BRIEF, client=client)
    assert set(got) == {picked[0][0]}
    assert notes == []
    assert len(client.calls) == 1


def test_concepts_for_rejects_a_figure_then_retries_and_does_not_cache_it() -> None:
    def answer(ids: list[str], n: int) -> list[dict[str, Any]]:
        title = "2 milioane de fani" if n == 1 else "Blind taste test"
        return [concept(ids[0], title) for _ in range(3)]

    client = ConceptClient(answer)
    got = concepts_for("Selly", "Pepsi", BRIEF, snippets(2), client=client)
    assert [c.title for c in got] == ["Blind taste test"] * 3
    assert len(client.calls) == 2


def test_generate_concepts_slow_call_times_out_with_no_concepts(
    conn: sqlite3.Connection, org: Organization
) -> None:
    picked = creators(conn, org.id, "Alpha", "Bravo")
    for cid, _ in picked:
        store(conn, snippets(cid))
    release = threading.Event()

    def slow_for_alpha(system: str) -> None:
        if "Alpha" in system:
            release.wait(5)

    try:
        started = time.monotonic()
        got, notes = generate_concepts(
            conn,
            org.id,
            picked,
            "Pepsi",
            BRIEF,
            client=ConceptClient(before=slow_for_alpha),
            timeout_s=0.3,
        )
        assert time.monotonic() - started < 3
    finally:
        release.set()
    alpha, bravo = (cid for cid, _ in picked)
    assert got[alpha] == [] and len(got[bravo]) == 3
    assert notes == ["Alpha: timed out"]


def test_generate_concepts_starts_no_call_once_cancelled(
    conn: sqlite3.Connection, org: Organization
) -> None:
    picked = creators(conn, org.id, "Alpha", "Bravo")
    for cid, _ in picked:
        store(conn, snippets(cid))
    cancelled = threading.Event()
    cancelled.set()
    client = ConceptClient()
    got, _ = generate_concepts(
        conn, org.id, picked, "Pepsi", BRIEF, client=client, cancelled=cancelled
    )
    assert client.calls == []
    assert all(v == [] for v in got.values())


def test_generate_concepts_ignores_another_orgs_creator(
    conn: sqlite3.Connection, org: Organization
) -> None:
    picked = creators(conn, org.id, "Alpha")
    store(conn, snippets(picked[0][0]))
    client = ConceptClient()
    got, notes = generate_concepts(conn, org.id + 1, picked, "Pepsi", BRIEF, client=client)
    assert got == {} and notes == [] and client.calls == []
