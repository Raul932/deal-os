"""Brand fit (#131): on every brief run the strong model judges each candidate against the brief,
1-10 with a one-line reason, from the creator's content profile, tone summary, past paid work by
category and largest audience age band. The match score takes fit / 10 as its largest part;
the offer card shows the reason. No figure on screen comes from the model's arithmetic."""

import json
import logging
from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.models.schemas import FitScore, ParsedBrief
from app.services.cache import CacheMissError
from app.services.content_profile import FitInput
from app.services.llm import LlmError, ModelClient, call_llm
from app.services.orgs import brand_key

logger = logging.getLogger(__name__)


class BrandFit(BaseModel):
    creator_id: int
    # The creator's name as the model wrote it: the model can shift ids on a long list with
    # gaps, so the name decides which creator a fit belongs to (see `_resolve`).
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    fit: FitScore
    reason: Annotated[str, StringConstraints(min_length=5, max_length=160)]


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
    """The creator a fit belongs to. The id holds when the name agrees with it, or when the name
    matches no creator; a name that matches exactly one other creator wins over the id (the
    model shifted it); a name shared by several creators none of which is the id gives None."""
    named = by_key.get(brand_key(fit.name), [])
    if fit.creator_id in named or (not named and fit.creator_id in inputs):
        return fit.creator_id
    if len(named) == 1:
        return named[0]
    return None


def brand_fits(
    brief: ParsedBrief, inputs: Mapping[int, FitInput], *, client: ModelClient | None = None
) -> dict[int, BrandFit] | None:
    """One strong-tier call that judges every creator in `inputs` against the brief. Each fit is
    placed by `_resolve` (id and name); creators the answer leaves out, and fits it cannot
    place, get no fit; a creator answered twice keeps the first. `{}` with no call when there
    are no inputs; None when the model fails, so the run scores without brand fit."""
    if not inputs:
        return {}
    try:
        answer = call_llm(
            "brand_fit", _user_text(brief, inputs), BrandFits, tier="strong", client=client
        )
    except (LlmError, CacheMissError) as error:
        logger.warning("brand fit unavailable: %s", error)
        return None
    by_key: dict[str, list[int]] = {}
    for cid in sorted(inputs):
        by_key.setdefault(brand_key(inputs[cid].name), []).append(cid)
    out: dict[int, BrandFit] = {}
    for fit in answer.fits:
        cid = _resolve(fit, inputs, by_key)
        if cid is None or cid in out:
            continue
        if cid != fit.creator_id:
            logger.info("brand fit for %s answered under id %s", inputs[cid].name, fit.creator_id)
        out[cid] = fit.model_copy(
            update={
                "creator_id": cid,
                "name": inputs[cid].name,
                "reason": " ".join(fit.reason.split()),
            }
        )
    return out
