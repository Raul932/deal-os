import hashlib
import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from chromadb import Collection
from chromadb.api.types import Documents, Embeddings

from app.models.schemas import CreatorCreate, Organization, ParsedBrief
from app.services.cache import JsonValue
from app.services.llm import LlmError
from app.services.orgs import add_creator
from app.services.transcripts import Chunk, Transcript, TranscriptLine
from app.services.vectors import replace_chunks, transcripts_collection
from app.services.voice import (
    PROFILE_SNIPPETS,
    brief_query,
    build_voice_profile,
    category_affinity,
    load_snippets,
    tone_fits,
    tone_summaries,
)
from scripts import voice_profiles as voice_cli
from tests.chroma_fakes import FakeEmbedding


@pytest.fixture(autouse=True)
def private_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The LLM cache goes to a temp directory, never to the shared data/."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))


TONE = "Fast, ironic Romanian vlogger who talks straight to camera."


class ScriptedClient:
    """Answers in order (the last one repeats) and records every call."""

    def __init__(self, *answers: dict[str, object]) -> None:
        self.answers = [json.dumps(a) for a in answers]
        self.calls: list[tuple[str, str]] = []

    @property
    def model_id(self) -> str:
        return "fake-voice"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append((system, user))
        return self.answers[min(len(self.calls), len(self.answers)) - 1]


def profile_answer(labels: Sequence[str], tone: str = TONE) -> dict[str, object]:
    return {"tone_summary": tone, "chunks": list(labels)}


def creator(conn: sqlite3.Connection, org_id: int, name: str = "Selly") -> int:
    return add_creator(conn, org_id, CreatorCreate(name=name))[0].id


def video(conn: sqlite3.Connection, creator_id: int, external_id: str) -> int:
    cur = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url)"
        " VALUES (?, 'youtube', ?, ?)",
        (creator_id, external_id, f"https://www.youtube.com/watch?v={external_id}"),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def store_chunks(
    conn: sqlite3.Connection,
    collection: Collection,
    org_id: int,
    creator_id: int,
    texts: Sequence[str],
    external_id: str = "y1",
) -> int:
    item = video(conn, creator_id, external_id)
    chunks = [
        Chunk(30 * i, 30 * i + 30, (TranscriptLine(30.0 * i, text),))
        for i, text in enumerate(texts)
    ]
    replace_chunks(
        collection,
        org_id=org_id,
        creator_id=creator_id,
        content_item_id=item,
        transcript=Transcript(external_id, "captions", "ro", ()),
        chunks=chunks,
    )
    return item


@pytest.fixture
def collection(tmp_path: Path) -> Collection:
    return transcripts_collection(tmp_path / "chroma", FakeEmbedding())


def tone_of(conn: sqlite3.Connection, creator_id: int) -> str | None:
    return conn.execute("SELECT tone_summary FROM creators WHERE id = ?", (creator_id,)).fetchone()[
        0
    ]


def test_profile_has_tone_and_ten_snippets_with_ids(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    texts = [f"fraza numarul {i}" for i in range(15)]
    store_chunks(conn, collection, org.id, cid, texts)
    picks = [f"c{i}" for i in (3, 1, 2, 4, 5, 6, 7, 8, 9, 15)]
    client = ScriptedClient(profile_answer(picks))

    snippets = build_voice_profile(conn, org.id, cid, collection, client=client)

    assert len(snippets) == PROFILE_SNIPPETS == 10
    assert [s.id for s in snippets] == [f"snippet-{cid}-{n}" for n in range(1, 11)]
    # c1..c15 label the chunks in order, so c3 is the third chunk ("fraza numarul 2").
    assert snippets[0].text == "fraza numarul 2"
    assert snippets[-1].text == "fraza numarul 14"
    assert snippets[0].start_sec == 60
    assert tone_of(conn, cid) == TONE
    assert load_snippets(conn, org.id, cid) == snippets
    assert load_snippets(conn, org.id + 1, cid) == []  # another org sees no snippets
    assert "c15: fraza numarul 14" in client.calls[0][1]


def test_profile_rejects_unknown_labels_then_retries(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    store_chunks(conn, collection, org.id, cid, [f"t{i}" for i in range(12)])
    good = [f"c{i}" for i in range(1, 11)]
    client = ScriptedClient(profile_answer(["c99", *good[1:]]), profile_answer(good))
    assert len(build_voice_profile(conn, org.id, cid, collection, client=client)) == 10
    assert len(client.calls) == 2


def test_creator_without_chunks_gets_no_profile(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    item = store_chunks(conn, collection, org.id, cid, [f"t{i}" for i in range(12)])
    build_voice_profile(
        conn,
        org.id,
        cid,
        collection,
        client=ScriptedClient(profile_answer([f"c{i}" for i in range(1, 11)])),
    )
    collection.delete(where={"content_item_id": item})
    client = ScriptedClient()

    assert build_voice_profile(conn, org.id, cid, collection, client=client) == []
    assert load_snippets(conn, org.id, cid) == []
    assert tone_of(conn, cid) is None
    assert client.calls == []


def test_fewer_than_ten_chunks_takes_all(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    store_chunks(conn, collection, org.id, cid, ["a", "b", "c", "d"])
    client = ScriptedClient({"tone_summary": TONE})
    snippets = build_voice_profile(conn, org.id, cid, collection, client=client)
    assert [s.text for s in snippets] == ["a", "b", "c", "d"]
    assert [s.id for s in snippets] == [f"snippet-{cid}-{n}" for n in range(1, 5)]
    assert tone_of(conn, cid) == TONE


def test_rebuild_replaces_snippets(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    store_chunks(conn, collection, org.id, cid, [f"t{i}" for i in range(12)])
    first = [f"c{i}" for i in range(1, 11)]
    second = [f"c{i}" for i in range(3, 13)]
    build_voice_profile(conn, org.id, cid, collection, client=ScriptedClient(profile_answer(first)))
    build_voice_profile(
        conn,
        org.id,
        cid,
        collection,
        client=ScriptedClient(profile_answer(second, "New tone.")),
        refresh=True,  # same chunks, same request: without it the cached answer comes back
    )
    stored = load_snippets(conn, org.id, cid)
    assert [s.text for s in stored] == [f"t{i}" for i in range(2, 12)]
    assert tone_of(conn, cid) == "New tone."


def test_chunks_are_sampled_round_robin_across_videos(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    store_chunks(conn, collection, org.id, cid, [f"a{i}" for i in range(40)], "y1")
    store_chunks(conn, collection, org.id, cid, [f"b{i}" for i in range(40)], "y2")
    client = ScriptedClient(profile_answer([f"c{i}" for i in range(1, 11)]))
    build_voice_profile(conn, org.id, cid, collection, client=client)
    user = client.calls[0][1]
    assert "c60:" in user and "c61:" not in user
    assert "a29" in user and "b29" in user and "a30" not in user


def test_other_creators_chunks_are_not_used(
    conn: sqlite3.Connection, org: Organization, collection: Collection
) -> None:
    cid = creator(conn, org.id)
    other = creator(conn, org.id, "Other")
    store_chunks(conn, collection, org.id, other, ["strain"], "o1")
    client = ScriptedClient()
    assert build_voice_profile(conn, org.id, cid, collection, client=client) == []


def test_script_reports_each_creator(
    conn: sqlite3.Connection,
    org: Organization,
    collection: Collection,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(voice_cli, "load_env", lambda: None)
    cid = creator(conn, org.id)
    creator(conn, org.id, "Silent")
    store_chunks(conn, collection, org.id, cid, [f"t{i}" for i in range(12)])
    client = ScriptedClient(profile_answer([f"c{i}" for i in range(1, 11)]))

    assert voice_cli.main(["--org", org.slug], collection=collection, client=client) == 0

    out = capsys.readouterr().out
    assert f"Selly: 10 snippets · tone: {TONE[:80]}" in out
    assert "Silent: no transcripts, no profile" in out


def test_script_one_failing_creator_does_not_stop_the_rest(
    conn: sqlite3.Connection,
    org: Organization,
    collection: Collection,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(voice_cli, "load_env", lambda: None)
    first = creator(conn, org.id, "Alpha")
    second = creator(conn, org.id, "Bravo")
    store_chunks(conn, collection, org.id, first, ["a", "b"], "a1")
    store_chunks(conn, collection, org.id, second, ["c", "d"], "b1")
    client = ScriptedClient({"tone_summary": ""}, {"tone_summary": ""}, {"tone_summary": TONE})

    assert voice_cli.main(["--org", org.slug], collection=collection, client=client) == 1

    out = capsys.readouterr().out
    assert "Alpha: failed:" in out
    assert "Bravo: 2 snippets" in out


# --- category affinity and tone fit (run time) ----------------------------------------------


class WordsEmbedding(FakeEmbedding):
    """Bag of words hashed into 32 dims and normalised: the same words give the same vector,
    disjoint words give orthogonal-ish vectors."""

    def __call__(self, input: Documents) -> Embeddings:
        out: Embeddings = []
        for doc in input:
            vec = np.zeros(32, dtype=np.float32)
            for word in doc.lower().split():
                vec[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 32] += 1.0
            norm = float(np.linalg.norm(vec)) or 1.0
            out.append(vec / norm)
        return out


@pytest.fixture
def word_collection(tmp_path: Path) -> Collection:
    return transcripts_collection(tmp_path / "words", WordsEmbedding())


def test_affinity_higher_for_matching_chunks(
    conn: sqlite3.Connection, org: Organization, word_collection: Collection
) -> None:
    gamer = creator(conn, org.id, "Gamer")
    cook = creator(conn, org.id, "Cook")
    store_chunks(conn, word_collection, org.id, gamer, ["gaming energy drink"] * 3, "g1")
    store_chunks(conn, word_collection, org.id, cook, ["soup recipe kitchen"] * 3, "k1")
    query = "gaming energy drink"
    high = category_affinity(word_collection, org.id, gamer, query)
    low = category_affinity(word_collection, org.id, cook, query)
    assert high is not None and low is not None
    assert high == pytest.approx(1.0, abs=1e-3)
    assert 0 <= low < high


def test_affinity_none_without_chunks(
    conn: sqlite3.Connection, org: Organization, word_collection: Collection
) -> None:
    cid = creator(conn, org.id)
    assert category_affinity(word_collection, org.id, cid, "anything") is None
    assert category_affinity(None, org.id, cid, "anything") is None


def test_brief_query_uses_objectives_else_brand_and_category() -> None:
    brief = ParsedBrief(
        brand="Pepsi",
        category="soft_drinks",
        target_age_bands=[],
        target_countries=[],
        objectives=["Summer launch", "Gen Z gaming"],
        mandatory_messages=[],
        exclusions=[],
    )
    assert brief_query(brief) == "Summer launch Gen Z gaming"
    assert brief_query(brief.model_copy(update={"objectives": []})) == "Pepsi soft_drinks"


def pepsi_brief() -> ParsedBrief:
    return ParsedBrief(
        brand="Pepsi",
        category="soft_drinks",
        target_age_bands=["18-24"],
        target_countries=["RO"],
        objectives=["Summer launch"],
        mandatory_messages=["Pepsi Max"],
        exclusions=["alcohol"],
    )


def test_tone_fits_ignores_unknown_ids_and_missing_is_none() -> None:
    client = ScriptedClient(
        {"fits": [{"creator_id": 1, "tone_fit": 0.8}, {"creator_id": 99, "tone_fit": 0.1}]}
    )
    fits = tone_fits(pepsi_brief(), {1: "ironic", 2: "calm"}, client=client)
    assert fits == {1: 0.8}
    assert '"creator_id": 2' in client.calls[0][1] or "creator_id: 2" in client.calls[0][1]


def test_tone_fit_out_of_range_fails_to_none() -> None:
    client = ScriptedClient({"fits": [{"creator_id": 1, "tone_fit": 1.5}]})
    assert tone_fits(pepsi_brief(), {1: "ironic"}, client=client) is None
    assert len(client.calls) == 2


def test_tone_fit_llm_error_is_none() -> None:
    class Down(ScriptedClient):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            raise LlmError("Gemini rate limit: try again in a minute")

    assert tone_fits(pepsi_brief(), {1: "ironic"}, client=Down()) is None


def test_tone_fit_no_call_without_summaries() -> None:
    client = ScriptedClient()
    assert tone_fits(pepsi_brief(), {}, client=client) == {}
    assert client.calls == []


def test_tone_summaries_skip_creators_without_one(
    conn: sqlite3.Connection, org: Organization
) -> None:
    a = creator(conn, org.id, "A")
    b = creator(conn, org.id, "B")
    conn.execute("UPDATE creators SET tone_summary = 'dry wit' WHERE id = ?", (a,))
    assert tone_summaries(conn, org.id, [a, b]) == {a: "dry wit"}


def test_voice_reads_are_scoped_to_the_org(
    conn: sqlite3.Connection, org: Organization, word_collection: Collection
) -> None:
    cid = creator(conn, org.id, "Mine")
    store_chunks(conn, word_collection, org.id, cid, ["gaming energy drink"] * 3, "m1")
    conn.execute("UPDATE creators SET tone_summary = 'dry wit' WHERE id = ?", (cid,))
    conn.commit()
    other = org.id + 1
    assert category_affinity(word_collection, org.id, cid, "gaming energy drink") is not None
    assert category_affinity(word_collection, other, cid, "gaming energy drink") is None
    assert tone_summaries(conn, org.id, [cid]) == {cid: "dry wit"}
    assert tone_summaries(conn, other, [cid]) == {}
