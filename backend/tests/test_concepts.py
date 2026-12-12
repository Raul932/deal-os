import json
import sqlite3
import threading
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
    has_price,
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
        return json.dumps({"concepts": [concept(ids[0], f"Idea {i}") for i in range(3)]})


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
    ("text", "priced"),
    [
        ("doar 49 lei", True),
        ("€500", True),
        ("1.500 lei", True),
        ("€2k", True),
        ("price 20", True),
        ("20 EUR", True),
        ("$15 off", True),
        ("Preț: 30", True),
        ("Top 3 momente", False),
        ("Europa", False),
        ("leii din parc", False),
        ("YouTube Short, 45 s", False),
    ],
)
def test_has_price(text: str, priced: bool) -> None:
    assert has_price(text) is priced


def test_concept_with_a_price_in_any_field_is_rejected() -> None:
    ids = {"snippet-2-1"}
    cases: tuple[tuple[str, object], ...] = (
        ("title", "Pepsi la 5 lei"),
        ("hook", "Doar €2 azi"),
        ("format", "Reel, price 10"),
        ("beats", ["Intro", "Costă 5 lei", "Outro"]),
    )
    for field, value in cases:
        priced = InVoiceConcept.model_validate(concept("snippet-2-1") | {field: value})
        assert valid_concepts([priced], ids) == [], field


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

    got, notes = generate_concepts(conn, picked, "Pepsi", BRIEF, client=client)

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
        conn, picked, "Pepsi", BRIEF, client=ConceptClient(before=before)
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
    got, notes = generate_concepts(conn, picked, "Pepsi", BRIEF, client=client)
    assert set(got) == {picked[0][0]}
    assert notes == []
    assert len(client.calls) == 1
