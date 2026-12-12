from pathlib import Path

from app.services.vectors import comments_collection, upsert_comments
from app.services.youtube import Comment
from tests.chroma_fakes import FakeEmbedding

COMMENTS = [
    Comment(f"t{i}", "vid1", f"comentariul {i}", like_count=10 - i, rank=i) for i in range(3)
]


def test_upsert_comments_idempotent(tmp_path: Path) -> None:
    collection = comments_collection(tmp_path / "chroma", FakeEmbedding())
    assert upsert_comments(collection, 7, COMMENTS) == 3
    assert upsert_comments(collection, 7, COMMENTS) == 3
    assert collection.count() == 3
    got = collection.get(ids=["t0"], include=["metadatas", "documents"])
    assert got["documents"] == ["comentariul 0"]
    metadatas = got["metadatas"]
    assert metadatas is not None
    assert dict(metadatas[0]) == {"creator_id": 7, "video_id": "vid1", "rank": 0, "like_count": 10}


def test_upsert_no_comments_is_zero(tmp_path: Path) -> None:
    collection = comments_collection(tmp_path / "chroma", FakeEmbedding())
    assert upsert_comments(collection, 7, []) == 0
    assert collection.count() == 0
