"""Brand fit (#131): on every brief run the strong model judges each candidate against the brief,
1-10 with a one-line reason, from the creator's content profile, tone summary, past paid work by
category and largest audience age band. The match score takes fit / 10 as its largest part;
the offer card shows the reason. No figure on screen comes from the model's arithmetic."""

import json
import logging
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.models.schemas import FitScore, ParsedBrief
from app.services.cache import CacheMissError
from app.services.content_profile import FitInput
from app.services.llm import LlmError, LlmValidationError, ModelClient, call_llm
from app.services.orgs import brand_key

logger = logging.getLogger(__name__)


REASON_MAX_CHARS = 160


class BrandFit(BaseModel):
    creator_id: int
    # The creator's name as the model wrote it: the model can shift ids on a long list with
    # gaps, so the name decides which creator a fit belongs to (see `_resolve`).
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    fit: FitScore
    # No maximum here: one over-long reason would fail the whole batch's validation. `_place`
    # trims it to `REASON_MAX_CHARS`.
    reason: Annotated[str, StringConstraints(min_length=5)]


class BrandFits(BaseModel):
    fits: list[BrandFit]


def _user_text(brief: ParsedBrief, inputs: Mapping[int, FitInput]) -> str:
    return json.dumps(
        {
            "brief": {
                "brand": brief.brand,
                "category": brief.category,
                "objectives": brief.objectives,
                "mandatory_messages": brief.mandatory_messages,
                "exclusions": brief.exclusions,
                "target_age_bands": brief.target_age_bands,
                "target_countries": brief.target_countries,
                "max_under18_share": brief.max_under18_share,
            },
            "creators": [
                {
                    "creator_id": cid,
                    "name": inputs[cid].name,
                    "content_profile": inputs[cid].content_profile,
                    "tone_summary": inputs[cid].tone_summary,
                    "paid_posts_by_category": inputs[cid].paid_categories,
                    "largest_audience_age_band": inputs[cid].top_age_band,
                }
                for cid in sorted(inputs)
            ],
        },
        ensure_ascii=False,
        indent=1,
    )


def _resolve(
    fit: BrandFit, inputs: Mapping[int, FitInput], by_key: Mapping[str, list[int]]
) -> int | None:
    """The creator a fit belongs to, by the name the model wrote back, never by the id alone:
    on a long list with gaps the model shifts ids. The id holds when its creator's name agrees;
    a name that matches exactly one creator wins over a wrong id; a name that matches nobody,
    or several creators none of which is the id, gives None (the fit is dropped)."""
    named = by_key.get(brand_key(fit.name), [])
    if fit.creator_id in named and fit.creator_id in inputs:
        return fit.creator_id
    if len(named) == 1:
        return named[0]
    return None


def _trim(reason: str) -> str:
    """The reason cut at a word boundary to `REASON_MAX_CHARS`, with an ellipsis."""
    if len(reason) <= REASON_MAX_CHARS:
        return reason
    return reason[: REASON_MAX_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _place(
    answer: BrandFits, inputs: Mapping[int, FitInput]
) -> tuple[dict[int, BrandFit], list[int]]:
    """The answer's fits by creator id, and the ids answered more than once. A fit no creator
    claims is dropped and logged; a creator answered twice keeps the first."""
    by_key: dict[str, list[int]] = {}
    for cid in sorted(inputs):
        by_key.setdefault(brand_key(inputs[cid].name), []).append(cid)
    out: dict[int, BrandFit] = {}
    repeated: list[int] = []
    for fit in answer.fits:
        cid = _resolve(fit, inputs, by_key)
        if cid is None:
            logger.warning(
                "brand fit for %r (id %s) matches no creator: dropped", fit.name, fit.creator_id
            )
            continue
        if cid in out:
            repeated.append(cid)
            continue
        if cid != fit.creator_id:
            logger.info("brand fit for %s answered under id %s", inputs[cid].name, fit.creator_id)
        out[cid] = fit.model_copy(
            update={
                "creator_id": cid,
                "name": inputs[cid].name,
                "reason": _trim(" ".join(fit.reason.split())),
            }
        )
    return out, repeated


def _complete(inputs: Mapping[int, FitInput]) -> Callable[[BrandFits], None]:
    """`call_llm`'s `check`: every creator sent comes back exactly once, so a partial answer is
    retried and never cached."""

    def check(answer: BrandFits) -> None:
        placed, repeated = _place(answer, inputs)
        missing = sorted(inputs[cid].name for cid in inputs if cid not in placed)
        problems: list[str] = []
        if missing:
            problems.append(f"no fit for {', '.join(missing)}")
        if repeated:
            problems.append(
                f"answered twice: {', '.join(sorted({inputs[c].name for c in repeated}))}"
            )
        if problems:
            raise ValueError(
                "every creator must be answered exactly once, with its creator_id and name"
                f" as given: {'; '.join(problems)}"
            )

    return check


def _ask(
    brief: ParsedBrief, inputs: Mapping[int, FitInput], client: ModelClient | None
) -> dict[int, BrandFit] | None:
    seen: list[BrandFits] = []
    complete = _complete(inputs)

    def check(answer: BrandFits) -> None:
        seen.append(answer)
        complete(answer)

    try:
        answer = call_llm(
            "brand_fit",
            _user_text(brief, inputs),
            BrandFits,
            tier="strong",
            client=client,
            check=check,
        )
    except LlmValidationError as error:
        if not seen:
            logger.warning("brand fit unavailable: %s", error)
            return None
        # Still partial after the retry (not cached): the creators it covers keep their fit, the
        # others are unknown.
        logger.warning("brand fit answer incomplete after a retry: %s", error)
        return _place(seen[-1], inputs)[0]
    except (LlmError, CacheMissError) as error:
        logger.warning("brand fit unavailable: %s", error)
        return None
    return _place(answer, inputs)[0]


def brand_fits(
    brief: ParsedBrief,
    inputs: Mapping[int, FitInput],
    *,
    client: ModelClient | None = None,
    timeout_s: float | None = None,
) -> dict[int, BrandFit] | None:
    """One strong-tier call that judges every creator in `inputs` against the brief. Each fit is
    placed by `_resolve` (id and name); the answer must cover every creator exactly once or it is
    asked for again and not cached (`_complete`); if it is still partial, the creators it leaves
    out get no fit. `{}` with no call when there are no inputs; None when the model fails or is
    not back after `timeout_s` seconds, so the run scores without brand fit."""
    if not inputs:
        return {}
    if timeout_s is None:
        return _ask(brief, inputs, client)
    if timeout_s <= 0:
        logger.warning("brand fit unavailable: no time left in the run")
        return None
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(_ask, brief, inputs, client)
    pool.shutdown(wait=False)  # a late call finishes alone; nobody waits for it
    try:
        return future.result(timeout=timeout_s)
    except FutureTimeout:
        logger.warning("brand fit unavailable: no answer within %.0f s", timeout_s)
        return None
