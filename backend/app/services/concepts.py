"""In-voice concepts: for each Tier 1 creator with a voice profile, the strong model writes 3
integration ideas that quote one of the creator's stored snippets. A concept that quotes a
snippet the creator does not have, or that holds a figure, is rejected: first by the answer's
schema and figure check (so `call_llm` retries once), then again by `valid_concepts`."""

import json
import re
import sqlite3
import threading
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any

from pydantic import BaseModel, Field, create_model

from app.models.schemas import InVoiceConcept, ParsedBrief
from app.services.llm import ModelClient, call_llm
from app.services.voice import VoiceSnippet, literal_of, load_snippets

CONCEPTS_PER_CREATOR = 3
MAX_WORKERS = 6

# A concept carries no figure at all: no price, discount, percentage, audience or performance
# count. The model gets no such numbers from us, so any it writes is invented. Words are matched
# whole ("Costi", "Costum" and "Pretty" pass); a Romanian number word that doubles as a common
# word ("una", "mie", "noua") and the English "one" are left out on purpose.
_NUMBER_WORDS = (
    "doi two două doua trei three patru four cinci five șase sase six șapte sapte seven"
    " opt eight nine zece ten zeci sută suta sute hundred mii thousand milion milioane million"
    " miliard miliarde billion"
)
_CURRENCY_WORDS = "eur euro euros lei leu ron usd dolar dolari dollar dollars"
_FIGURE = re.compile(
    rf"\d|[€$£%]|(?<!\w)(?:{'|'.join((_NUMBER_WORDS + ' ' + _CURRENCY_WORDS).split())})(?!\w)",
    re.IGNORECASE,
)
# A length like "45 s" or "2 min" is how the format field says how long the video runs.
_DURATION = re.compile(r"\d+\s*(?:s|sec|secunde|seconds|min|minute|minutes)(?!\w)", re.IGNORECASE)


def has_figure(text: str, *, brand: str = "", duration_ok: bool = False) -> bool:
    """True when `text` holds a digit, a currency sign or word, `%` or a number word. The brand's
    own name is ignored ("7UP"); `duration_ok` lets a length such as "45 s" through."""
    if brand:
        text = re.sub(re.escape(brand), " ", text, flags=re.IGNORECASE)
    if duration_ok:
        text = _DURATION.sub(" ", text)
    return _FIGURE.search(text) is not None


def _figure_field(c: InVoiceConcept, brand: str) -> str | None:
    for name, value in (("title", c.title), ("hook", c.hook)):
        if has_figure(value, brand=brand):
            return name
    if has_figure(c.format, brand=brand, duration_ok=True):
        return "format"
    return "beats" if any(has_figure(b, brand=brand) for b in c.beats) else None


def valid_concepts(
    concepts: Sequence[InVoiceConcept], snippet_ids: Collection[str], brand: str = ""
) -> list[InVoiceConcept]:
    """The concepts that quote one of `snippet_ids` and hold no figure."""
    return [
        c
        for c in concepts
        if c.quoted_snippet_id in snippet_ids and _figure_field(c, brand) is None
    ]


def _figure_check(brand: str) -> Callable[[Any], None]:
    """The `call_llm` check: raises when any concept holds a figure, so the model is asked
    again and the answer is not cached."""

    def check(answer: Any) -> None:
        for raw in answer.model_dump(mode="json")["concepts"]:
            field = _figure_field(InVoiceConcept.model_validate(raw), brand)
            if field is not None:
                raise ValueError(
                    f"{field} holds a number, price, discount or percentage; concepts never"
                    " contain figures. Write quantities out of the text."
                )

    return check


def _answer_schema(snippet_ids: Sequence[str]) -> type[BaseModel]:
    """`{concepts: [exactly 3 InVoiceConcept]}` with `quoted_snippet_id` limited to this
    creator's snippet IDs."""
    quoted_type = literal_of(snippet_ids)
    concept: type[BaseModel] = create_model(  # pyright: ignore[reportCallIssue, reportUnknownVariableType]
        "InVoiceConcept",
        __base__=InVoiceConcept,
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
        check=_figure_check(brand),
        variables={
            "count": str(CONCEPTS_PER_CREATOR),
            "creator": creator_name,
            "brand": brand,
            "brief": _brief_text(brief),
            "snippets": "\n".join(f"{s.id}: {' '.join(s.text.split())}" for s in snippets),
        },
    )
    raw: list[dict[str, Any]] = answer.model_dump(mode="json")["concepts"]
    return valid_concepts([InVoiceConcept.model_validate(c) for c in raw], set(ids), brand)


def generate_concepts(
    conn: sqlite3.Connection,
    org_id: int,
    picked: Sequence[tuple[int, str]],
    brand: str,
    brief: ParsedBrief,
    *,
    client: ModelClient,
    max_workers: int = MAX_WORKERS,
    cancelled: threading.Event | None = None,
    timeout_s: float | None = None,
) -> tuple[dict[int, list[InVoiceConcept]], list[str]]:
    """Concepts for the org's picked `(creator_id, name)` with a voice profile, one call per
    creator,
    all in parallel. A creator whose call fails gets `[]` and a note; a creator without a
    profile is left out with no call and no note. No call starts once `cancelled` is set. After
    `timeout_s` seconds a creator whose answer has not come back gets `[]` and a note, and the
    late answer is dropped: the run never waits longer."""
    jobs = [(cid, name, s) for cid, name in picked if (s := load_snippets(conn, org_id, cid))]
    if not jobs:
        return {}, []

    def one(job: tuple[int, str, list[VoiceSnippet]]) -> list[InVoiceConcept] | Exception:
        _, name, snippets = job
        if cancelled is not None and cancelled.is_set():
            return RuntimeError("the run ended")
        try:
            return concepts_for(name, brand, brief, snippets, client=client)
        except Exception as error:  # one creator's failure must not cost the others
            return error

    pool = ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(jobs))))
    futures: list[Future[list[InVoiceConcept] | Exception]] = [pool.submit(one, j) for j in jobs]
    wait(futures, timeout=timeout_s)
    pool.shutdown(wait=False, cancel_futures=True)  # a late call finishes alone; nobody waits
    concepts: dict[int, list[InVoiceConcept]] = {}
    notes: list[str] = []
    for (cid, name, _), future in zip(jobs, futures, strict=True):
        result = future.result() if future.done() and not future.cancelled() else None
        if result is None:
            concepts[cid] = []
            notes.append(f"{name}: timed out")
        elif isinstance(result, Exception):
            concepts[cid] = []
            notes.append(f"{name}: {result}")
        else:
            concepts[cid] = result
    return concepts, notes
