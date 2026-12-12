import json
from pathlib import Path

import pytest

from app.services.cache import JsonValue
from app.services.detection import (
    AudioCandidate,
    AudioHit,
    AudioMentionList,
    Brand,
    BrandTerm,
    audio_hits,
    best_per_brand,
    locate_quote,
    match_chunks,
    speech_brands,
    verify_audio,
)
from app.services.transcripts import Chunk, TranscriptLine

SUPERBET = Brand("Superbet", "betting", (BrandTerm("Superbet", "Superbet", "word"),))
BETANO = Brand("Betano", "betting", (BrandTerm("Betano", "Betano", "word"),))
BRANDS = [SUPERBET, BETANO]


def chunk(start: int, *lines: tuple[float, str]) -> Chunk:
    return Chunk(start, start + 30, tuple(TranscriptLine(s, t) for s, t in lines))


SPONSOR_CHUNK = chunk(60, (61.4, "multumim superbet pentru"), (64.0, "sustinere"))


class FakeClient:
    def __init__(self, mentions: list[dict[str, JsonValue]]) -> None:
        self.answer = json.dumps({"mentions": mentions})
        self.calls: list[tuple[str, str, dict[str, JsonValue]]] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append((system, user, schema))
        return self.answer


class Exploding:
    @property
    def model_id(self) -> str:
        return "boom"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise AssertionError("no LLM call expected")


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def mention(
    brand: str, quote: str, sponsored: bool = True, conf: float = 0.9
) -> dict[str, JsonValue]:
    return {
        "brand": brand,
        "is_sponsored": sponsored,
        "quote": quote,
        "timestamp_sec": 999,
        "confidence": conf,
    }


def test_no_match_means_no_llm_call() -> None:
    chunks = [chunk(0, (1.0, "azi mergem la mare"))]
    candidates = match_chunks(chunks, BRANDS)
    assert candidates == []
    assert verify_audio("titlu", candidates, BRANDS, client=Exploding()) == ([], 0)


def test_only_matching_chunks_are_sent() -> None:
    chunks = [
        chunk(0, (1.0, "salut tuturor")),
        SPONSOR_CHUNK,
        chunk(90, (91.0, "ne vedem data viitoare")),
    ]
    candidates = match_chunks(chunks, BRANDS)
    assert candidates == [AudioCandidate(SPONSOR_CHUNK, ("Superbet",))]
    client = FakeClient([])
    verify_audio("Vlog", candidates, BRANDS, client=client)
    assert len(client.calls) == 1
    _, user, schema = client.calls[0]
    assert "VIDEO: Vlog" in user
    assert "PIECE 60s-90s (matched: Superbet)" in user
    assert "[61] multumim superbet pentru" in user
    assert "salut tuturor" not in user
    assert "ne vedem" not in user
    assert schema == AudioMentionList.model_json_schema()


def test_speech_brands_relax_case_and_tag() -> None:
    brands = speech_brands(
        [
            Brand("Orange", "telecom", (BrandTerm("Orange", "Orange", "case"),)),
            Brand("Glovo", "delivery", (BrandTerm("Glovo", "@glovo_ro", "tag"),)),
        ]
    )
    chunks = [chunk(0, (1.0, "abonamentul orange")), chunk(30, (31.0, "comand pe glovo_ro"))]
    found = match_chunks(chunks, brands)
    assert [c.brands for c in found] == [("Orange",), ("Glovo",)]


def test_speech_brands_keep_exclude() -> None:
    brand = Brand(
        "Bolt",
        "mobility",
        (BrandTerm("Bolt", "Bolt", "word"), BrandTerm("Bolt", "Usain Bolt", "exclude")),
    )
    assert match_chunks([chunk(0, (1.0, "ca usain bolt"))], speech_brands([brand])) == []


def test_locate_quote_ignores_case_diacritics_punctuation() -> None:
    assert locate_quote(SPONSOR_CHUNK, "Mulțumim, Superbet!") == 61


def test_locate_quote_across_lines_uses_first_line() -> None:
    assert locate_quote(SPONSOR_CHUNK, "superbet pentru sustinere") == 61
    assert locate_quote(SPONSOR_CHUNK, "Susținere.") == 64


def test_locate_quote_not_found() -> None:
    assert locate_quote(SPONSOR_CHUNK, "pariuri la superbet") is None
    assert locate_quote(SPONSOR_CHUNK, "!!") is None


def test_verify_drops_unmatched_brand_and_unfound_quote() -> None:
    candidates = match_chunks([SPONSOR_CHUNK], BRANDS)
    client = FakeClient(
        [mention("Betano", "multumim superbet"), mention("Superbet", "joaca acum la superbet")]
    )
    assert verify_audio("t", candidates, BRANDS, client=client) == ([], 2)


def test_verify_sets_timestamp_from_line_and_sponsored() -> None:
    candidates = match_chunks([SPONSOR_CHUNK], BRANDS)
    client = FakeClient([mention("superbet", "multumim superbet")])
    hits, dropped = verify_audio("t", candidates, BRANDS, client=client)
    assert hits == [AudioHit("Superbet", "betting", True, "multumim superbet", 61, 0.9)]
    assert dropped == 0


def test_verify_clamps_confidence() -> None:
    candidates = match_chunks([SPONSOR_CHUNK], BRANDS)
    client = FakeClient([mention("Superbet", "multumim superbet", conf=7)])
    hits, _ = verify_audio("t", candidates, BRANDS, client=client)
    assert hits[0].confidence == 1.0


def test_best_per_brand_prefers_sponsored_then_confidence() -> None:
    hits = [
        AudioHit("Superbet", "betting", False, "a", 10, 0.99),
        AudioHit("Superbet", "betting", True, "b", 50, 0.7),
        AudioHit("Superbet", "betting", True, "c", 40, 0.8),
        AudioHit("Betano", "betting", False, "d", 70, 0.6),
        AudioHit("Betano", "betting", False, "e", 5, 0.6),
    ]
    assert best_per_brand(hits) == [
        AudioHit("Betano", "betting", False, "e", 5, 0.6),
        AudioHit("Superbet", "betting", True, "c", 40, 0.8),
    ]


EMAG = Brand("eMAG", "retail", (BrandTerm("eMAG", "eMAG", "word"),))
TWO = [SUPERBET, EMAG]


def test_verify_drops_quote_of_another_brand_even_when_both_matched() -> None:
    """I1: a Superbet quote filed under eMAG (matched elsewhere in passing) is dropped."""
    chunks = [
        chunk(0, (1.0, "videoclipul e sustinut de superbet")),
        chunk(600, (610.0, "am comandat de pe emag")),
    ]
    candidates = match_chunks(chunks, TWO)
    client = FakeClient([mention("eMAG", "videoclipul e sustinut de superbet")])
    assert verify_audio("t", candidates, TWO, client=client) == ([], 1)


def test_verify_time_comes_from_the_brands_chunk() -> None:
    """I2: the quote 'emag' is said at 40s in passing and at 610s in the sponsored read."""
    chunks = [
        chunk(30, (40.0, "ma uit pe emag")),
        chunk(600, (610.0, "emag")),
    ]
    candidates = match_chunks(chunks, TWO)
    answer = mention("eMAG", "emag")
    answer["timestamp_sec"] = 612
    hits, _ = verify_audio("t", candidates, TWO, client=FakeClient([answer]))
    assert [h.timestamp_sec for h in hits] == [610]


def test_verify_time_falls_back_to_first_chunk_of_the_brand() -> None:
    chunks = [chunk(0, (4.0, "emag")), chunk(600, (610.0, "emag"))]
    hits, _ = verify_audio(
        "t", match_chunks(chunks, TWO), TWO, client=FakeClient([mention("eMAG", "emag")])
    )
    assert [h.timestamp_sec for h in hits] == [4]


def test_audio_hits_skips_the_model_without_candidates() -> None:
    chunks = [chunk(0, (1.0, "azi mergem la mare"))]
    assert audio_hits("titlu", chunks, BRANDS, client=Exploding()) == ([], 0)


def test_audio_hits_returns_best_per_brand() -> None:
    chunks = [chunk(60, (61.4, "multumim superbet pentru"), (64.0, "superbet e tare"))]
    client = FakeClient(
        [
            mention("Superbet", "multumim superbet pentru", sponsored=True, conf=0.7),
            mention("Superbet", "superbet e tare", sponsored=False, conf=0.9),
        ]
    )
    hits, dropped = audio_hits("titlu", chunks, BRANDS, client=client)
    assert dropped == 0
    assert [(h.brand, h.is_sponsored, h.timestamp_sec) for h in hits] == [("Superbet", True, 61)]
    assert len(client.calls) == 1
