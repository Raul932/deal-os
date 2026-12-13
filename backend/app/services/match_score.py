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

from collections.abc import Sequence

from app.models.schemas import Audience, ScoreParts
from app.services.audience import TARGET_AGE_MIN_SHARE, TARGET_COUNTRY_MIN_SHARE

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


WHY_LIMIT = 2


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _audience_reason(
    fit: float,
    audience: Audience | None,
    target_bands: Sequence[str],
    target_countries: Sequence[str],
    target_default: str | None = None,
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
    reason = f"Audience fit {_pct(fit)}" + (f": {', '.join(reached)}" if reached else "")
    if target_default:
        reason += f" (default for {target_default}, not the brand's measured audience)"
    return reason


def why_reasons(
    parts: ScoreParts,
    brand_fit: int | None,
    audience: Audience | None,
    target_bands: Sequence[str],
    target_countries: Sequence[str],
    *,
    rank: int,
    total: int,
    target_default: str | None = None,
) -> list[str]:
    """Why a creator is in Tier 1 (#159): the known parts above 0, most weighted points
    (weight × value) first, at most `WHY_LIMIT`. A creator with no such part gets their rank,
    so every pick has at least one reason. The figures are match scores, never euros.
    Brand fit (the largest part) counts only when the model rated this creator (`brand_fit`,
    1-10; None: unknown, never shown as 0). Its reason is the figure alone: the model's sentence
    is the card's `brand_fit_reason`, shown beside it. A target that is the category default
    is labelled as one in the audience reason."""
    scored: list[tuple[float, str]] = []
    if brand_fit is not None and parts.brand_fit:
        scored.append((BRAND_FIT_WEIGHT * parts.brand_fit, f"Brand fit {brand_fit}/10"))
    if parts.audience_fit:
        reason = _audience_reason(
            parts.audience_fit, audience, target_bands, target_countries, target_default
        )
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
