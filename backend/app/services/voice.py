"""A creator's voice profile: a tone summary and up to 10 transcript snippets that show how the
creator talks. The fast model picks the snippets by label from the creator's stored 30-second
chunks; the snippet text is always the chunk's own text, never words the model wrote. Built
offline by `scripts.voice_profiles`, after `scripts.transcripts`."""

import json
import logging
import sqlite3
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from chromadb import Collection, Where
from pydantic import BaseModel, Field, create_model, model_validator

from app.models.schemas import ParsedBrief
from app.services.cache import CacheMissError
from app.services.llm import LlmError, ModelClient, call_llm

logger = logging.getLogger(__name__)

PROFILE_SNIPPETS = 10
SAMPLE_CHUNKS = 60
AFFINITY_RESULTS = 5
AFFINITY_TOP = 3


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


def load_snippets(conn: sqlite3.Connection, org_id: int, creator_id: int) -> list[VoiceSnippet]:
    """The creator's stored snippets; none when the creator belongs to another org."""
    rows = conn.execute(
        "SELECT v.id, v.creator_id, v.content_item_id, v.start_sec, v.text FROM voice_snippets v"
        " JOIN creators c ON c.id = v.creator_id"
        " WHERE c.org_id = ? AND v.creator_id = ? ORDER BY v.rank",
        (org_id, creator_id),
    ).fetchall()
    return [VoiceSnippet(r[0], r[1], r[2], r[3], r[4]) for r in rows]


def tone_summaries(
    conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int]
) -> dict[int, str]:
    """The stored tone summaries of the org's given creators; creators without one, and other
    orgs' creators, are left out."""
    if not creator_ids:
        return {}
    marks = ", ".join("?" for _ in creator_ids)
    rows = conn.execute(
        f"SELECT id, tone_summary FROM creators WHERE org_id = ? AND id IN ({marks})"
        " AND tone_summary IS NOT NULL AND tone_summary != ''",
        (org_id, *creator_ids),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


# --- In the run: category affinity and tone fit ------------------------------------------------


def brief_query(brief: ParsedBrief) -> str:
    """What the creator's chunks are compared with: the objectives, else brand and category."""
    if brief.objectives:
        return " ".join(brief.objectives)
    return " ".join(p for p in (brief.brand, brief.category) if p)


def category_affinity(
    collection: Collection | None, org_id: int, creator_id: int, query: str
) -> float | None:
    """How close the creator's own words come to the brief: the mean of `1 - d/2` (cosine
    similarity for squared L2 on normalised embeddings, floored at 0) over the creator's 3
    nearest chunks, to 4 places. Only this org's chunks count. None without a collection, a
    query or any chunk."""
    if collection is None or not query.strip():
        return None
    where: Where = {"$and": [{"org_id": org_id}, {"creator_id": creator_id}]}
    has_chunks = collection.get(where=where, limit=1, include=[])["ids"]
    if not has_chunks:
        return None
    result = collection.query(
        query_texts=[query],
        where=where,
        n_results=AFFINITY_RESULTS,
        include=["distances"],
    )
    distances = sorted((result["distances"] or [[]])[0])[:AFFINITY_TOP]
    if not distances:
        return None
    similarities = [max(0.0, 1.0 - d / 2) for d in distances]
    return round(min(1.0, sum(similarities) / len(similarities)), 4)


class ToneFit(BaseModel):
    creator_id: int
    tone_fit: float = Field(ge=0, le=1)


class ToneFits(BaseModel):
    fits: list[ToneFit]


def tone_fits(
    brief: ParsedBrief, summaries: Mapping[int, str], *, client: ModelClient
) -> dict[int, float] | None:
    """One fast-tier call that rates every creator's tone summary against the brief, 0-1.
    Creators the answer leaves out (and IDs it invents) get no value. `{}` with no call when
    there are no summaries; None when the model fails, so the run scores without tone."""
    if not summaries:
        return {}
    user = json.dumps(
        {
            "brief": {
                "brand": brief.brand,
                "category": brief.category,
                "objectives": brief.objectives,
                "mandatory_messages": brief.mandatory_messages,
                "exclusions": brief.exclusions,
            },
            "creators": [
                {"creator_id": cid, "tone_summary": summaries[cid]} for cid in sorted(summaries)
            ],
        },
        ensure_ascii=False,
        indent=1,
    )
    try:
        answer = call_llm("tone_fit", user, ToneFits, client=client)
    except (LlmError, CacheMissError) as error:
        logger.warning("tone fit unavailable: %s", error)
        return None
    return {f.creator_id: round(f.tone_fit, 4) for f in answer.fits if f.creator_id in summaries}
