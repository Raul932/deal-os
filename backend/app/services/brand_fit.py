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

logger = logging.getLogger(__name__)


class BrandFit(BaseModel):
    creator_id: int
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


def brand_fits(
    brief: ParsedBrief, inputs: Mapping[int, FitInput], *, client: ModelClient | None = None
) -> dict[int, BrandFit] | None:
    """One strong-tier call that judges every creator in `inputs` against the brief. Creators
    the answer leaves out, and ids it invents, get no fit; a creator answered twice keeps the
    first. `{}` with no call when there are no inputs; None when the model fails, so the run
    scores without brand fit."""
    if not inputs:
        return {}
    try:
        answer = call_llm(
            "brand_fit", _user_text(brief, inputs), BrandFits, tier="strong", client=client
        )
    except (LlmError, CacheMissError) as error:
        logger.warning("brand fit unavailable: %s", error)
        return None
    out: dict[int, BrandFit] = {}
    for fit in answer.fits:
        if fit.creator_id in inputs and fit.creator_id not in out:
            out[fit.creator_id] = fit.model_copy(update={"reason": " ".join(fit.reason.split())})
    return out
