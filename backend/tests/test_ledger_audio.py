import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest
from chromadb import Collection

from app.models.schemas import Organization
from app.services.cache import JsonValue
from app.services.content import IngestedPost
from app.services.ledger import (
    AUDIO_DETECTOR,
    AudioDeps,
    detect_audio_creator,
    detect_creator,
    evidence_link,
)
from app.services.transcripts import TranscriptBlockedError, TranscriptSources
from app.services.vectors import transcripts_collection
from tests.chroma_fakes import FakeEmbedding
from tests.test_ledger import make_creator_with_posts, seed_sponsors, transport, youtube_post

SPONSOR_LINES: JsonValue = {
    "language": "ro",
    "lines": [
        {"start": 2.0, "text": "salut tuturor"},
        {"start": 61.4, "text": "multumim superbet pentru"},
        {"start": 64.0, "text": "sustinere"},
    ],
}


class Captions:
    """Fake caption fetcher: per video id an answer, or an exception to raise."""

    def __init__(self, answers: dict[str, JsonValue | Exception]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, video_id: str, languages: Sequence[str]) -> JsonValue:
        self.calls.append(video_id)
        answer = self.answers.get(video_id)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeClient:
    def __init__(self, mentions: list[dict[str, JsonValue]], model: str = "fake") -> None:
        self.answer = json.dumps({"mentions": mentions})
        self.model = model
        self.calls = 0

    @property
    def model_id(self) -> str:
        return self.model

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls += 1
        return self.answer


def superbet(sponsored: bool = True) -> dict[str, JsonValue]:
    return {
        "brand": "Superbet",
        "is_sponsored": sponsored,
        "quote": "multumim superbet pentru sustinere",
        "timestamp_sec": 5,
        "confidence": 0.9,
    }


def no_download(video_id: str, dest_dir: Path) -> Path:
    raise AssertionError("no audio download expected")


def deps(
    tmp_path: Path,
    captions: Captions,
    client: FakeClient,
    collection: Collection | None = None,
) -> AudioDeps:
    http = httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(500)))
    sources = TranscriptSources(
        fetcher=captions, downloader=no_download, http=http, groq_key="gsk-test"
    )
    if collection is None:
        collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    return AudioDeps(sources=sources, collection=collection, client=client)


def _audio_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM brand_exposures WHERE detector = ? ORDER BY id", (AUDIO_DETECTOR,)
    ).fetchall()


@pytest.fixture
def selly(conn: sqlite3.Connection, org: Organization) -> int:
    seed_sponsors(conn, org.id)
    return make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog de duminica")])


def test_evidence_link() -> None:
    assert evidence_link("abc", 61) == "https://www.youtube.com/watch?v=abc&t=61s"


def test_spoken_sponsorship_is_a_paid_row_with_link(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    client = FakeClient([superbet()])
    report = detect_audio_creator(
        conn,
        org.id,
        selly,
        deps(tmp_path, Captions({"y1": SPONSOR_LINES}), client),
        demo=frozenset(),
    )
    [row] = _audio_rows(conn)
    assert row["exposure_type"] == "paid_ad"
    assert row["brand"] == "Superbet"
    assert row["category"] == "betting"
    assert row["timestamp_sec"] == 61
    assert row["evidence_url"] == "https://www.youtube.com/watch?v=y1&t=61s"
    assert row["matched_text"].startswith('"multumim superbet')
    assert row["matched_text"].endswith("[spoken sponsorship]")
    assert row["posted_at"] == "2026-11-20T10:00:00+00:00"
    assert (report.videos, report.captions, report.candidates, report.written) == (1, 1, 1, 1)
    assert report.chunks == 2
    assert [(m.brand, m.exposure_type, m.timestamp_sec) for m in report.mentions] == [
        ("Superbet", "paid_ad", 61)
    ]


def test_plain_mention_is_audio_mention(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    client = FakeClient([superbet(sponsored=False)])
    detect_audio_creator(
        conn,
        org.id,
        selly,
        deps(tmp_path, Captions({"y1": SPONSOR_LINES}), client),
        demo=frozenset(),
    )
    [row] = _audio_rows(conn)
    assert row["exposure_type"] == "audio_mention"
    assert row["matched_text"].endswith("[spoken mention]")


def test_chunks_are_stored(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    detect_audio_creator(
        conn,
        org.id,
        selly,
        deps(tmp_path, Captions({"y1": SPONSOR_LINES}), FakeClient([]), collection),
        demo=frozenset(),
    )
    got = collection.get(where={"creator_id": selly})
    assert sorted(got["ids"]) == sorted(
        [f"{i}:0" for i in _item_ids(conn)] + [f"{i}:60" for i in _item_ids(conn)]
    )


def _item_ids(conn: sqlite3.Connection) -> list[int]:
    return [r["id"] for r in conn.execute("SELECT id FROM content_items").fetchall()]


def test_rerun_prunes_audio_rows_only(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    seed_sponsors(conn, org.id)
    creator = make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog cu eMAG #ad")])
    detect_creator(conn, org.id, creator, http=transport()[0])
    captions = Captions({"y1": SPONSOR_LINES})
    detect_audio_creator(
        conn, org.id, creator, deps(tmp_path, captions, FakeClient([superbet()])), demo=frozenset()
    )
    assert len(_audio_rows(conn)) == 1
    report = detect_audio_creator(
        conn,
        org.id,
        creator,
        deps(tmp_path, captions, FakeClient([], model="fake-2")),
        demo=frozenset(),
    )
    assert _audio_rows(conn) == []
    assert report.removed == 1
    layer1 = conn.execute("SELECT brand FROM brand_exposures WHERE detector = 'layer1_text'")
    assert [r["brand"] for r in layer1] == ["eMAG"]


def test_blocked_video_keeps_rows_and_run_goes_on(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    seed_sponsors(conn, org.id)
    creator = make_creator_with_posts(
        conn, org.id, [youtube_post("y1", "Unu"), youtube_post("y2", "Doi")]
    )
    first = Captions({"y1": SPONSOR_LINES, "y2": None})
    detect_audio_creator(
        conn, org.id, creator, deps(tmp_path, first, FakeClient([superbet()])), demo=frozenset()
    )
    before = [dict(r) for r in _audio_rows(conn)]
    assert len(before) == 1

    second = Captions({"y1": TranscriptBlockedError("RequestBlocked"), "y2": SPONSOR_LINES})
    report = detect_audio_creator(
        conn,
        org.id,
        creator,
        deps(tmp_path, second, FakeClient([superbet()], model="fake-2")),
        demo=frozenset(),
        refresh=True,
    )
    assert report.blocked == 1
    assert any("y1" in note for note in report.notes)
    assert second.calls == ["y1", "y2"] or second.calls == ["y2", "y1"]
    rows = [dict(r) for r in _audio_rows(conn)]
    assert before[0] in rows
    assert len(rows) == 2


def test_non_demo_creator_without_captions_is_skipped(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    report = detect_audio_creator(
        conn,
        org.id,
        selly,
        deps(tmp_path, Captions({"y1": None}), FakeClient([])),
        demo=frozenset(),
    )
    assert report.no_captions == 1
    assert _audio_rows(conn) == []


class BrokenCollection:
    def delete(self, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    def add(self, **kwargs: object) -> None:
        raise RuntimeError("disk full")


def test_chroma_failure_still_runs_layer2(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    audio = deps(tmp_path, Captions({"y1": SPONSOR_LINES}), FakeClient([superbet()]))
    audio = AudioDeps(
        sources=audio.sources,
        collection=BrokenCollection(),  # pyright: ignore[reportArgumentType]
        client=audio.client,
    )
    report = detect_audio_creator(conn, org.id, selly, audio, demo=frozenset())
    assert any("disk full" in note for note in report.notes)
    assert len(_audio_rows(conn)) == 1


def test_creator_outside_org_is_refused(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    with pytest.raises(ValueError):
        detect_audio_creator(
            conn, org.id + 1, selly, deps(tmp_path, Captions({}), FakeClient([])), demo=frozenset()
        )


def test_video_without_post_date_keeps_its_audio_rows(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    """I3: posted_at NULL must not prune the rows an earlier run wrote."""
    captions = Captions({"y1": SPONSOR_LINES})
    detect_audio_creator(
        conn, org.id, selly, deps(tmp_path, captions, FakeClient([superbet()])), demo=frozenset()
    )
    before = [dict(r) for r in _audio_rows(conn)]
    assert len(before) == 1
    conn.execute("UPDATE content_items SET posted_at = NULL")
    conn.execute("UPDATE brand_exposures SET posted_at = posted_at")
    conn.commit()
    report = detect_audio_creator(
        conn,
        org.id,
        selly,
        deps(tmp_path, captions, FakeClient([superbet()], model="fake-2")),
        demo=frozenset(),
    )
    assert [dict(r) for r in _audio_rows(conn)] == before
    assert report.skipped_no_date == 1 and report.removed == 0
    assert any("no post date" in note for note in report.notes)


def test_unexpected_error_in_one_video_does_not_stop_the_run(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    """S1 and S2: video y1 raises, y2 is still processed, the error is counted."""
    seed_sponsors(conn, org.id)
    creator = make_creator_with_posts(
        conn, org.id, [youtube_post("y1", "Unu"), youtube_post("y2", "Doi")]
    )
    captions = Captions({"y1": ValueError("boom"), "y2": SPONSOR_LINES})
    report = detect_audio_creator(
        conn, org.id, creator, deps(tmp_path, captions, FakeClient([superbet()])), demo=frozenset()
    )
    assert report.errors == 1
    assert any(n.startswith("y1: error: ValueError: boom") for n in report.notes)
    assert report.videos == 2 and report.written == 1
    assert len(_audio_rows(conn)) == 1


def test_whisper_error_is_counted(
    conn: sqlite3.Connection, org: Organization, selly: int, tmp_path: Path
) -> None:
    """S2: a demo video without captions and without a Groq key is an error, not silence."""
    audio = deps(tmp_path, Captions({"y1": None}), FakeClient([]))
    audio = AudioDeps(
        sources=TranscriptSources(
            fetcher=audio.sources.fetcher,
            downloader=no_download,
            http=audio.sources.http,
            groq_key=None,
        ),
        collection=audio.collection,
        client=audio.client,
    )
    report = detect_audio_creator(conn, org.id, selly, audio, demo=frozenset({"selly"}))
    assert report.errors == 1


def _youtube(video_id: str, day: int, sponsored: bool = False) -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title="Vlog",
        posted_at=f"2026-10-{day:02d}T10:00:00+00:00",
        views=1,
        comments_count=1,
        is_sponsored=sponsored,
    )


def test_layer_2_covers_the_newest_ten_and_the_paid_flagged(  # S2
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    seed_sponsors(conn, org.id)
    videos = [_youtube(f"v{day:02d}", day, sponsored=day == 1) for day in range(1, 31)]
    creator_id = make_creator_with_posts(conn, org.id, videos)
    captions = Captions({})
    report = detect_audio_creator(
        conn,
        org.id,
        creator_id,
        deps(tmp_path, captions, FakeClient([])),
        demo=frozenset(),
    )
    expected = {f"v{day:02d}" for day in range(21, 31)} | {"v01"}
    assert set(captions.calls) == expected
    assert report.videos == 11
