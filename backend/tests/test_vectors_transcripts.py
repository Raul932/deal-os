from pathlib import Path

from chromadb import Collection

from app.services.transcripts import Chunk, Transcript, TranscriptLine
from app.services.vectors import comments_collection, replace_chunks, transcripts_collection
from tests.chroma_fakes import FakeEmbedding


def transcript(video_id: str = "abc") -> Transcript:
    return Transcript(video_id, "captions", "ro", ())


def chunk(start: int, text: str) -> Chunk:
    return Chunk(start, start + 30, (TranscriptLine(float(start) + 1, text),))


def store(collection: Collection, content_item_id: int, chunks: list[Chunk], video: str = "abc"):
    return replace_chunks(
        collection,
        org_id=1,
        creator_id=7,
        content_item_id=content_item_id,
        transcript=transcript(video),
        chunks=chunks,
    )


def test_replace_chunks_holds_start_creator_video(tmp_path: Path) -> None:
    collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    chunks = [chunk(0, "salut"), chunk(30, "azi"), chunk(90, "final")]
    assert store(collection, 11, chunks) == 3
    got = collection.get(where={"creator_id": 7})
    assert set(got["ids"]) == {"11:0", "11:30", "11:90"}
    by_id = dict(zip(got["ids"], got["metadatas"] or [], strict=True))
    docs = dict(zip(got["ids"], got["documents"] or [], strict=True))
    assert by_id["11:30"] == {
        "org_id": 1,
        "creator_id": 7,
        "content_item_id": 11,
        "video_id": "abc",
        "start_sec": 30,
        "end_sec": 60,
        "source": "captions",
        "language": "ro",
    }
    assert docs == {"11:0": "salut", "11:30": "azi", "11:90": "final"}


def test_replace_chunks_rerun_replaces_the_video(tmp_path: Path) -> None:
    collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    store(collection, 11, [chunk(0, "a"), chunk(30, "b"), chunk(60, "c")])
    store(collection, 12, [chunk(0, "other")], video="xyz")
    store(collection, 11, [chunk(30, "new")])
    assert collection.get(where={"content_item_id": 11})["ids"] == ["11:30"]
    assert collection.get(where={"content_item_id": 12})["ids"] == ["12:0"]


def test_replace_with_no_chunks_only_deletes(tmp_path: Path) -> None:
    collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    store(collection, 11, [chunk(0, "a")])
    assert store(collection, 11, []) == 0
    assert collection.get(where={"content_item_id": 11})["ids"] == []


def test_transcripts_and_comments_are_separate_collections(tmp_path: Path) -> None:
    transcripts = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    comments = comments_collection(tmp_path / "chroma", FakeEmbedding())
    store(transcripts, 11, [chunk(0, "a")])
    assert transcripts.name == "transcripts"
    assert comments.count() == 0
