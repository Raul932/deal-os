"""Every euro figure in the app comes from here, from `config/pricing.yaml`. Pure functions, no
I/O beyond reading the config. Results are rounded to cents half-up, here only: the
backend is the single source of rounded euro figures and the frontend shows them as sent.
The one exception is `frontend/lib/pricing.ts`, the tested mirror of `creator_price`, `cents`
and `offer_total` for the live slider preview (it rounds with its own half-up `toCents`, since
float `Math.round(x * 100) / 100` gives 1.00 for 1.005). A change here must update
`frontend/lib/pricing.ts` and `frontend/lib/pricing.test.ts` too."""

import math
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from app.config import PricingConfig, load_pricing


def cents(x: float) -> float:
    """Rounds to cents, half-up, on the decimal value as written (2.675 → 2.68)."""
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def creator_tier(median_views_10: int, cfg: PricingConfig | None = None) -> str:
    """micro below `mid`, mid below `top`, top from `top` (creator_tier_min_views)."""
    bounds = (cfg or load_pricing()).creator_tier_min_views
    if median_views_10 >= bounds["top"]:
        return "top"
    if median_views_10 >= bounds["mid"]:
        return "mid"
    return "micro"


def creator_cpm(
    median_views_10: int, default_cpm_eur: float | None, cfg: PricingConfig | None = None
) -> float:
    """The creator's own CPM if set, otherwise the CPM of their tier."""
    if default_cpm_eur is not None:
        return default_cpm_eur
    cfg = cfg or load_pricing()
    return cfg.creator_cpm_eur.by_tier[creator_tier(median_views_10, cfg)]


def creator_price(median_views_10: int, cpm_eur: float) -> float:
    return cents(median_views_10 / 1000 * cpm_eur)


def cast_reach_factor(cast_median_views: int | None, cfg: PricingConfig | None = None) -> float:
    """1 + per_million_median_views × cast views / 1e6, capped at `max`. No cast gives 1.0."""
    if cast_median_views is None:
        return 1.0
    reach = (cfg or load_pricing()).cast_reach_factor
    return min(1 + reach.per_million_median_views * cast_median_views / 1_000_000, reach.max)


def slot_price(
    production_type: str,
    integration_level: str,
    cast_median_views: int | None,
    cfg: PricingConfig | None = None,
) -> float:
    """slot_base_eur[type] × integration_multiplier[level] × cast reach factor. An unknown
    type or level raises KeyError."""
    cfg = cfg or load_pricing()
    base = cfg.slot_base_eur[production_type]
    multiplier = cfg.integration_multiplier[integration_level]
    return cents(base * multiplier * cast_reach_factor(cast_median_views, cfg))


def offer_total(prices: Iterable[float]) -> float:
    """The exact decimal sum of the prices, rounded to cents half-up."""
    total = sum((Decimal(repr(p)) for p in prices), Decimal(0))
    return float(total.quantize(Decimal("0.01"), ROUND_HALF_UP))


def internal_asset_price(base_price_eur: float) -> float:
    """An owned event's price: its configured base price, in cents."""
    return cents(base_price_eur)


def budget_recovery_totals(budget_eur: float, values: Iterable[float]) -> tuple[float, float]:
    """What the covered slots add up to, in cents, and the percent of the budget it recovers
    (one decimal; 0 for a budget that is not positive)."""
    covered = round(sum(values), 2)
    percent = round(covered / budget_eur * 100, 1) if budget_eur > 0 else 0.0
    return covered, percent


def tier2_cap(budget_eur: float, cfg: PricingConfig | None = None) -> float:
    """The most Tier 2 may cost: tier2_budget_multiplier × the brief's budget, in cents."""
    return cents(budget_eur * (cfg or load_pricing()).tier2_budget_multiplier)


def counter_budget(spend_eur: float, cfg: PricingConfig | None = None) -> float:
    """A counter-campaign's budget: the smallest step of `counter_budget_steps` at or above the
    rival's estimated spend. Above the top step, the spend rounded up to a multiple of it."""
    steps = sorted((cfg or load_pricing()).counter_budget_steps)
    for step in steps:
        if spend_eur <= step:
            return cents(step)
    top = steps[-1]
    return cents(math.ceil(spend_eur / top) * top)
