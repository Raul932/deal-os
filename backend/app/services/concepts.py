"""In-voice concepts: for each Tier 1 creator with a voice profile, the strong model writes 3
integration ideas that quote one of the creator's stored snippets. A concept that quotes a
snippet the creator does not have, or that names a price, is rejected: first by the answer's
schema (so `call_llm` retries once), then again by `valid_concepts` after the call."""

import json
import re
import sqlite3
from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel, Field, create_model, model_validator

from app.models.schemas import InVoiceConcept, ParsedBrief
from app.services.llm import ModelClient, call_llm
from app.services.voice import VoiceSnippet, literal_of, load_snippets

CONCEPTS_PER_CREATOR = 3
MAX_WORKERS = 6

_CURRENCY = r"(?:[€$£]|\b(?:eur|euro|lei|ron|usd)\b)"
_PRICE = re.compile(
    rf"\d.{{0,3}}?{_CURRENCY}|{_CURRENCY}.{{0,3}}?\d|\b(?:preț|pret|price|cost)\w*.{{0,10}}?\d",
    re.IGNORECASE,
)


def has_price(text: str) -> bool:
    """True when `text` names a price: a currency marker within 3 characters of a digit, or a
    price word followed by a digit within 10. A bare number ("Top 3 momente") is not a price."""
    return _PRICE.search(text) is not None


def _priced_field(c: InVoiceConcept) -> str | None:
    for name, value in (("title", c.title), ("hook", c.hook), ("format", c.format)):
        if has_price(value):
            return name
    return "beats" if any(has_price(b) for b in c.beats) else None


def valid_concepts(
    concepts: Sequence[InVoiceConcept], snippet_ids: Collection[str]
) -> list[InVoiceConcept]:
    """The concepts that quote one of `snippet_ids` and name no price."""
    return [c for c in concepts if c.quoted_snippet_id in snippet_ids and _priced_field(c) is None]


def _no_price(self: Any) -> Any:
    field = _priced_field(self)
    if field is not None:
        raise ValueError(f"{field} names a price; concepts never contain prices")
    return self


def _answer_schema(snippet_ids: Sequence[str]) -> type[BaseModel]:
    """`{concepts: [exactly 3 InVoiceConcept]}` with `quoted_snippet_id` limited to this
    creator's snippet IDs and no price in any field."""
    quoted_type = literal_of(snippet_ids)
    concept: type[BaseModel] = create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
        "InVoiceConcept",
        __base__=InVoiceConcept,
        __validators__={"no_price": model_validator(mode="after")(_no_price)},  # pyright: ignore[reportArgumentType]
        quoted_snippet_id=(quoted_type, ...),
    )
    return create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
        "InVoiceConcepts",
        concepts=(
            list[concept],  # pyright: ignore[reportInvalidTypeForm]
            Field(min_length=CONCEPTS_PER_CREATOR, max_length=CONCEPTS_PER_CREATOR),
        ),
    )


def _brief_text(brief: ParsedBrief) -> str:
    return json.dumps(
        {
            "category": brief.category,
            "objectives": brief.objectives,
            "mandatory_messages": brief.mandatory_messages,
            "exclusions": brief.exclusions,
            "target_age_bands": brief.target_age_bands,
            "target_countries": brief.target_countries,
            "timeline": brief.timeline,
        },
        ensure_ascii=False,
    )


def concepts_for(
    creator_name: str,
    brand: str,
    brief: ParsedBrief,
    snippets: Sequence[VoiceSnippet],
    *,
    client: ModelClient,
) -> list[InVoiceConcept]:
    """3 concepts for one creator, each quoting one of `snippets`. Raises `LlmError` (or
    `CacheMissError`) when the model fails."""
    ids = [s.id for s in snippets]
    answer = call_llm(
        "in_voice_concepts",
        f"Write the {CONCEPTS_PER_CREATOR} concepts for {creator_name} now.",
        _answer_schema(ids),
        tier="strong",
        client=client,
        variables={
            "count": str(CONCEPTS_PER_CREATOR),
            "creator": creator_name,
            "brand": brand,
            "brief": _brief_text(brief),
            "snippets": "\n".join(f"{s.id}: {' '.join(s.text.split())}" for s in snippets),
        },
    )
    raw: list[dict[str, Any]] = answer.model_dump(mode="json")["concepts"]
    return valid_concepts([InVoiceConcept.model_validate(c) for c in raw], set(ids))


def generate_concepts(
    conn: sqlite3.Connection,
    picked: Sequence[tuple[int, str]],
    brand: str,
    brief: ParsedBrief,
    *,
    client: ModelClient,
    max_workers: int = MAX_WORKERS,
) -> tuple[dict[int, list[InVoiceConcept]], list[str]]:
    """Concepts for each picked `(creator_id, name)` with a voice profile, one call per creator,
    all in parallel. A creator whose call fails gets `[]` and a note; a creator without a
    profile is left out with no call and no note."""
    jobs = [(cid, name, s) for cid, name in picked if (s := load_snippets(conn, cid))]
    if not jobs:
        return {}, []

    def one(job: tuple[int, str, list[VoiceSnippet]]) -> list[InVoiceConcept] | Exception:
        _, name, snippets = job
        try:
            return concepts_for(name, brand, brief, snippets, client=client)
        except Exception as error:  # one creator's failure must not cost the others
            return error

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(jobs)))) as pool:
        results = list(pool.map(one, jobs))
    concepts: dict[int, list[InVoiceConcept]] = {}
    notes: list[str] = []
    for (cid, name, _), result in zip(jobs, results, strict=True):
        if isinstance(result, Exception):
            concepts[cid] = []
            notes.append(f"{name}: {result}")
        else:
            concepts[cid] = result
    return concepts, notes
