"""The match score: four parts, each 0-1, weighted and scaled by the weights in use.

A creator without audience data counts as audience fit `UNKNOWN_FIT`. Category affinity and
tone fit are left out of both sums when they are unknown (no transcripts, no voice profile or
the tone model unavailable), so such a creator is scored on audience and momentum alone."""

from app.models.schemas import ScoreParts

AUDIENCE_FIT_WEIGHT = 0.40
MOMENTUM_WEIGHT = 0.25
CATEGORY_AFFINITY_WEIGHT = 0.20
TONE_FIT_WEIGHT = 0.15
UNKNOWN_FIT = 0.5  # no audience data: neither rewarded nor punished


def match_score(parts: ScoreParts) -> float:
    """Σ weight × part / Σ weight over the parts in use, to 4 places."""
    fit = parts.audience_fit if parts.audience_fit is not None else UNKNOWN_FIT
    used = [
        (AUDIENCE_FIT_WEIGHT, fit),
        (MOMENTUM_WEIGHT, parts.engagement_momentum or 0.0),
        (CATEGORY_AFFINITY_WEIGHT, parts.category_affinity),
        (TONE_FIT_WEIGHT, parts.tone_fit),
    ]
    pairs = [(w, v) for w, v in used if v is not None]
    return round(sum(w * v for w, v in pairs) / sum(w for w, _ in pairs), 4)
