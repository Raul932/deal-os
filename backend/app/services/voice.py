"""A creator's voice profile: a tone summary and up to 10 transcript snippets that show how the
creator talks. The fast model picks the snippets by label from the creator's stored 30-second
chunks; the snippet text is always the chunk's own text, never words the model wrote. Built
offline by `scripts.voice_profiles`, after `scripts.transcripts`."""

import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from chromadb import Collection
from pydantic import BaseModel, Field, create_model, model_validator

from app.services.llm import ModelClient, call_llm

PROFILE_SNIPPETS = 10
SAMPLE_CHUNKS = 60


@dataclass(frozen=True)
class VoiceSnippet:
    id: str
    creator_id: int
    content_item_id: int
    start_sec: int
    text: str


@dataclass(frozen=True)
class _StoredChunk:
    content_item_id: int
    start_sec: int
    text: str


def literal_of(values: Sequence[str]) -> Any:
    """`Literal[*values]`, built at run time: the schema then lists the allowed values."""
    return cast(Any, Literal).__getitem__(tuple(values))


def snippet_id(creator_id: int, n: int) -> str:
    return f"snippet-{creator_id}-{n}"


def _sample_chunks(collection: Collection, org_id: int, creator_id: int) -> list[_StoredChunk]:
    """Up to `SAMPLE_CHUNKS` of the creator's chunks, round-robin over the videos (newest
    content item first), each video in time order. Deterministic, so the LLM cache hits."""
    got = collection.get(where={"$and": [{"org_id": org_id}, {"creator_id": creator_id}]})
    by_video: dict[int, list[_StoredChunk]] = defaultdict(list)
    for meta, doc in zip(got["metadatas"] or [], got["documents"] or [], strict=True):
        item = int(cast(int, meta["content_item_id"]))
        by_video[item].append(_StoredChunk(item, int(cast(int, meta["start_sec"])), doc))
    videos = [
        sorted(by_video[k], key=lambda c: c.start_sec) for k in sorted(by_video, reverse=True)
    ]
    sample: list[_StoredChunk] = []
    depth = max((len(v) for v in videos), default=0)
    for rank in range(depth):
        for chunks in videos:
            if rank < len(chunks):
                sample.append(chunks[rank])
                if len(sample) == SAMPLE_CHUNKS:
                    return sample
    return sample


def _profile_schema(labels: Sequence[str]) -> type[BaseModel]:
    """`tone_summary`, plus exactly `PROFILE_SNIPPETS` distinct chunk labels when there are
    more chunks than that to choose from."""
    if len(labels) <= PROFILE_SNIPPETS:
        return create_model("VoiceProfile", tone_summary=(str, Field(min_length=1)))

    def distinct(self: Any) -> Any:
        if len(set(self.chunks)) != len(self.chunks):
            raise ValueError("chunks must be distinct labels")
        return self

    labels_type = list[literal_of(labels)]  # pyright: ignore[reportInvalidTypeForm]
    return create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
        "VoiceProfile",
        tone_summary=(str, Field(min_length=1)),
        chunks=(
            labels_type,
            Field(min_length=PROFILE_SNIPPETS, max_length=PROFILE_SNIPPETS),
        ),
        __validators__={"distinct": model_validator(mode="after")(distinct)},  # pyright: ignore[reportArgumentType]
    )


def _clear(conn: sqlite3.Connection, creator_id: int) -> None:
    conn.execute("DELETE FROM voice_snippets WHERE creator_id = ?", (creator_id,))
    conn.execute("UPDATE creators SET tone_summary = NULL WHERE id = ?", (creator_id,))


def build_voice_profile(
    conn: sqlite3.Connection,
    org_id: int,
    creator_id: int,
    collection: Collection,
    *,
    client: ModelClient | None = None,
    refresh: bool = False,
) -> list[VoiceSnippet]:
    """Builds and stores the creator's profile, replacing any earlier one. A creator with no
    transcript chunks gets no profile: earlier snippets and the tone summary are cleared and
    `[]` is returned, with no LLM call."""
    chunks = _sample_chunks(collection, org_id, creator_id)
    if not chunks:
        _clear(conn, creator_id)
        conn.commit()
        return []
    labels = [f"c{i}" for i in range(1, len(chunks) + 1)]
    by_label = dict(zip(labels, chunks, strict=True))
    name = conn.execute("SELECT name FROM creators WHERE id = ?", (creator_id,)).fetchone()[0]
    user = f"Creator: {name}\n\n" + "\n".join(
        f"{label}: {' '.join(c.text.split())}" for label, c in by_label.items()
    )
    answer = call_llm(
        "voice_profile",
        user,
        _profile_schema(labels),
        client=client,
        variables={"count": str(min(PROFILE_SNIPPETS, len(labels)))},
        refresh=refresh,
    )
    tone = cast(str, answer.model_dump()["tone_summary"]).strip()
    picked = cast(list[str], answer.model_dump().get("chunks") or labels)
    snippets = [
        VoiceSnippet(
            snippet_id(creator_id, n),
            creator_id,
            by_label[label].content_item_id,
            by_label[label].start_sec,
            by_label[label].text,
        )
        for n, label in enumerate(picked, start=1)
    ]
    _clear(conn, creator_id)
    conn.executemany(
        "INSERT INTO voice_snippets (id, creator_id, content_item_id, start_sec, text, rank)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            (s.id, s.creator_id, s.content_item_id, s.start_sec, s.text, n)
            for n, s in enumerate(snippets, start=1)
        ],
    )
    conn.execute("UPDATE creators SET tone_summary = ? WHERE id = ?", (tone, creator_id))
    conn.commit()
    return snippets


def load_snippets(conn: sqlite3.Connection, creator_id: int) -> list[VoiceSnippet]:
    rows = conn.execute(
        "SELECT id, creator_id, content_item_id, start_sec, text FROM voice_snippets"
        " WHERE creator_id = ? ORDER BY rank",
        (creator_id,),
    ).fetchall()
    return [VoiceSnippet(r[0], r[1], r[2], r[3], r[4]) for r in rows]
