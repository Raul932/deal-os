"""The match score: four parts, each 0-1, weighted and scaled by the weights in use.

A creator without audience data counts as audience fit `UNKNOWN_FIT`. Category affinity and
tone fit are left out of both sums when they are unknown (no transcripts, no voice profile or
the tone model unavailable), so such a creator is scored on audience and momentum alone."""

from collections.abc import Sequence

from app.models.schemas import Audience, ScoreParts
from app.services.audience import TARGET_AGE_MIN_SHARE, TARGET_COUNTRY_MIN_SHARE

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


WHY_LIMIT = 2


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _audience_reason(
    fit: float,
    audience: Audience | None,
    target_bands: Sequence[str],
    target_countries: Sequence[str],
) -> str:
    """ "Audience fit 82%: 25-34, RO": the target bands and countries where the creator's
    audience passes the target thresholds of `combined_target`."""
    reached: list[str] = []
    if audience is not None:
        ages, countries = audience.age_band_shares, audience.country_shares
        reached += [b for b in target_bands if ages.get(b, 0.0) >= TARGET_AGE_MIN_SHARE]
        reached += [
            c for c in target_countries if countries.get(c.upper(), 0.0) >= TARGET_COUNTRY_MIN_SHARE
        ]
    return f"Audience fit {_pct(fit)}" + (f": {', '.join(reached)}" if reached else "")


def why_reasons(
    parts: ScoreParts,
    audience: Audience | None,
    target_bands: Sequence[str],
    target_countries: Sequence[str],
    *,
    rank: int,
    total: int,
) -> list[str]:
    """Why a creator is in Tier 1 (#159): the known parts above 0, most weighted points
    (weight × value) first, at most `WHY_LIMIT`. A creator with no such part gets their rank,
    so every pick has at least one reason. The figures are match scores, never euros."""
    scored: list[tuple[float, str]] = []
    if parts.audience_fit:
        reason = _audience_reason(parts.audience_fit, audience, target_bands, target_countries)
        scored.append((AUDIENCE_FIT_WEIGHT * parts.audience_fit, reason))
    if parts.engagement_momentum:
        momentum = parts.engagement_momentum
        reason = f"Momentum {_pct(momentum)}: posting and engaging recently"
        scored.append((MOMENTUM_WEIGHT * momentum, reason))
    if parts.category_affinity:
        affinity = parts.category_affinity
        reason = f"Talks about the brief's topics: {_pct(affinity)} affinity"
        scored.append((CATEGORY_AFFINITY_WEIGHT * affinity, reason))
    if parts.tone_fit:
        reason = f"Tone fits the brief: {_pct(parts.tone_fit)}"
        scored.append((TONE_FIT_WEIGHT * parts.tone_fit, reason))
    scored.sort(key=lambda x: -x[0])  # stable: ties keep the part order
    return [r for _, r in scored[:WHY_LIMIT]] or [f"Ranked #{rank} of {total} candidates"]
