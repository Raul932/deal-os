"""ChromaDB on disk under `data/chroma`. The `comments` collection holds top YouTube comments:
the text, keyed by the comment id, with only `creator_id`, `video_id`, `rank` and `like_count`
as metadata. Nothing about who wrote a comment is stored."""

from collections.abc import Sequence
from pathlib import Path

import chromadb
from chromadb import Collection
from chromadb.api.types import Documents, EmbeddingFunction

from app.config import data_dir
from app.services.youtube import Comment

COMMENTS = "comments"


def comments_collection(
    path: Path | None = None, embedding_function: EmbeddingFunction[Documents] | None = None
) -> Collection:
    """The `comments` collection. Without `embedding_function`, Chroma's default local model
    (downloaded once on first use)."""
    client = chromadb.PersistentClient(path=str(path or data_dir() / "chroma"))
    if embedding_function is None:
        return client.get_or_create_collection(COMMENTS)
    return client.get_or_create_collection(
        COMMENTS,
        embedding_function=embedding_function,  # pyright: ignore[reportArgumentType]
    )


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
