"""ChromaDB on disk under `data/chroma`, two collections.

- `comments`: top YouTube comments: the text, keyed by the comment id, with only `creator_id`,
  `video_id`, `rank` and `like_count` as metadata. Nothing about who wrote a comment is stored.
- `transcripts`: 30-second transcript chunks, keyed `{content_item_id}:{start_sec}`, with the
  org, creator, content item, video, start and end second, source and language."""

from collections.abc import Sequence
from pathlib import Path

import chromadb
from chromadb import Collection
from chromadb.api.types import Documents, EmbeddingFunction

from app.config import data_dir
from app.services.transcripts import Chunk, Transcript
from app.services.youtube import Comment

COMMENTS = "comments"
TRANSCRIPTS = "transcripts"


def _collection(
    name: str, path: Path | None, embedding_function: EmbeddingFunction[Documents] | None
) -> Collection:
    """Without `embedding_function`, Chroma's default local model (downloaded once on first
    use)."""
    client = chromadb.PersistentClient(path=str(path or data_dir() / "chroma"))
    if embedding_function is None:
        return client.get_or_create_collection(name)
    return client.get_or_create_collection(
        name,
        embedding_function=embedding_function,  # pyright: ignore[reportArgumentType]
    )


def warm_embedding_model() -> None:
    """Downloads and loads Chroma's default local model (79 MB the first time), so no run pays
    for it inside its time limit."""
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    DefaultEmbeddingFunction()(["warm up"])


def comments_collection(
    path: Path | None = None, embedding_function: EmbeddingFunction[Documents] | None = None
) -> Collection:
    return _collection(COMMENTS, path, embedding_function)


def transcripts_collection(
    path: Path | None = None, embedding_function: EmbeddingFunction[Documents] | None = None
) -> Collection:
    return _collection(TRANSCRIPTS, path, embedding_function)


def upsert_comments(collection: Collection, creator_id: int, comments: Sequence[Comment]) -> int:
    """Upserts by comment id, so a rerun never duplicates. Returns the number written."""
    if not comments:
        return 0
    collection.upsert(
        ids=[c.id for c in comments],
        documents=[c.text for c in comments],
        metadatas=[
            {
                "creator_id": creator_id,
                "video_id": c.video_id,
                "rank": c.rank,
                "like_count": c.like_count,
            }
            for c in comments
        ],
    )
    return len(comments)


def replace_chunks(
    collection: Collection,
    *,
    org_id: int,
    creator_id: int,
    content_item_id: int,
    transcript: Transcript,
    chunks: Sequence[Chunk],
) -> int:
    """Replaces the video's chunks: a rerun never leaves an old window behind. Returns the
    number written."""
    collection.delete(where={"content_item_id": content_item_id})
    if not chunks:
        return 0
    collection.add(
        ids=[f"{content_item_id}:{c.start_sec}" for c in chunks],
        documents=[c.text for c in chunks],
        metadatas=[
            {
                "org_id": org_id,
                "creator_id": creator_id,
                "content_item_id": content_item_id,
                "video_id": transcript.video_id,
                "start_sec": c.start_sec,
                "end_sec": c.end_sec,
                "source": transcript.source,
                "language": transcript.language or "",
            }
            for c in chunks
        ],
    )
    return len(chunks)
