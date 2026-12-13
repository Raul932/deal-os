"""The match score: five parts, each 0-1, weighted and scaled by the weights in use.

Brand fit (#131) is the model's 1-10 judgement of the creator against the brief, as fit / 10,
and the largest part. A creator without audience data counts as audience fit `UNKNOWN_FIT`.
Brand fit, category affinity and tone fit are left out of both sums when they are unknown (the
brand-fit model unavailable, no transcripts, no voice profile or the tone model unavailable),
so such a creator is scored on the parts that are known.

Rule for a creator the brand-fit judge did not rate while it rated others (no content profile,
or left out of its answer): the run scores it a neutral brand fit of `UNKNOWN_FIT` (0.5), not
the missing part, so it cannot outrank a creator rated above average through the absent 0.35
(`match_creators`). Its card still shows the brand fit as unknown. When the judge failed for the
whole run, nobody has the part and the others are scaled as above."""

from app.models.schemas import ScoreParts

BRAND_FIT_WEIGHT = 0.35
AUDIENCE_FIT_WEIGHT = 0.30
MOMENTUM_WEIGHT = 0.15
CATEGORY_AFFINITY_WEIGHT = 0.10
TONE_FIT_WEIGHT = 0.10
UNKNOWN_FIT = 0.5  # no audience data: neither rewarded nor punished


def match_score(parts: ScoreParts) -> float:
    """Σ weight × part / Σ weight over the parts in use, to 4 places."""
    fit = parts.audience_fit if parts.audience_fit is not None else UNKNOWN_FIT
    used = [
        (BRAND_FIT_WEIGHT, parts.brand_fit),
        (AUDIENCE_FIT_WEIGHT, fit),
        (MOMENTUM_WEIGHT, parts.engagement_momentum or 0.0),
        (CATEGORY_AFFINITY_WEIGHT, parts.category_affinity),
        (TONE_FIT_WEIGHT, parts.tone_fit),
    ]
    pairs = [(w, v) for w, v in used if v is not None]
    return round(sum(w * v for w, v in pairs) / sum(w for w, _ in pairs), 4)
