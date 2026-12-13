"""Every euro figure in the app comes from here, from `config/pricing.yaml`. Pure functions, no
I/O beyond reading the config. Results are rounded to cents half-up, here only: the
backend is the single source of rounded euro figures and the frontend shows them as sent.
The one exception is `frontend/lib/pricing.ts`, the tested mirror of `creator_price`, `cents`
and `offer_total` for the live slider preview (it rounds with its own half-up `toCents`, since
float `Math.round(x * 100) / 100` gives 1.00 for 1.005). A change here must update
`frontend/lib/pricing.ts` and `frontend/lib/pricing.test.ts` too.

The pricing-rule functions (`category_part`, `category_factor`, `partner_factor`,
`brand_factor`, `premium_price`) are not mirrored in `frontend/lib/pricing.ts`: the frontend
shows the price and build-up the backend sent. `effective_cpm` is mirrored by
`effectiveCpmCents` and `is_high_cpm` by `isHighCpm`, so the projected views and the offer CPM
move at once when a creator is switched or repriced (#131); the same rule holds for them.
`offer_price` (base x category multiplier x partner discount) is mirrored by
`offerPriceCents`, for the fee editor preview only:
the saved total comes from the backend (`current_total`). A change to `offer_price` must update
`offerPriceCents` and the shared cases in both test files. `package_total` (with
`deliverable_unit`) is mirrored by `packageTotalCents`, so a changed deliverable quantity
reprices the card at once (#131); the same rule holds for it. `apply_terms` is mirrored by
`applyTermsCents`, so a deal term set on the deal page reprices every creator at once (#131);
`term_lines` by `termLines` in `frontend/lib/deal-terms.ts` (same labels, same order)."""

import math
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.config import PricingConfig, load_pricing

FactorSource = Literal["creator", "org", "default"]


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


def starting_fee(
    median_views_10: int, default_cpm_eur: float | None, cfg: PricingConfig | None = None
) -> float:
    """The base fee of a creator who has none set yet: their old views × CPM price, rounded
    half-up to whole euros. Every creator is priced from a base fee; this only fills the gap
    until someone types one in the pricing editor."""
    cpm = creator_cpm(median_views_10, default_cpm_eur, cfg)
    exact = Decimal(median_views_10) / 1000 * Decimal(repr(cpm))
    return float(exact.quantize(Decimal(1), ROUND_HALF_UP))


def cpm_base(views: int, cpm_eur: float) -> float:
    """views / 1000 × CPM in exact decimals, not rounded to cents: the base the category and
    partner multipliers apply to (`offer_price` rounds once, half-up)."""
    return float(Decimal(views) / 1000 * Decimal(repr(cpm_eur)))


def category_factor(category: str | None, cfg: PricingConfig | None = None) -> float:
    """The brand category's factor, else `brand_factor.default` (also for no category)."""
    factors = (cfg or load_pricing()).brand_factor
    if category is None:
        return factors.default
    return factors.by_category.get(category, factors.default)


def partner_factor(is_partner: bool, cfg: PricingConfig | None = None) -> float:
    """`brand_factor.ecosystem_partner` for an ecosystem partner brand, else 1.0."""
    return (cfg or load_pricing()).brand_factor.ecosystem_partner if is_partner else 1.0


def brand_factor(category: str | None, is_partner: bool, cfg: PricingConfig | None = None) -> float:
    """The category factor × the partner factor, unrounded."""
    cfg = cfg or load_pricing()
    return category_factor(category, cfg) * partner_factor(is_partner, cfg)


def category_part(
    category: str | None, own_factors: Mapping[str, float], cfg: PricingConfig | None = None
) -> tuple[float, FactorSource]:
    """The category multiplier for one creator and where it comes from: the creator's own
    multiplier for the category ("creator"), else the organization's default for it ("org"),
    else the default for all other categories ("default", also with no category)."""
    factors = (cfg or load_pricing()).brand_factor
    if category is None:
        return factors.default, "default"
    if category in own_factors:
        return own_factors[category], "creator"
    if category in factors.by_category:
        return factors.by_category[category], "org"
    return factors.default, "default"


def offer_price(base_eur: float, category_factor: float, partner_factor: float) -> float:
    """base × category multiplier × partner factor, multiplied in exact decimals and rounded
    to cents half-up once."""
    exact = Decimal(repr(base_eur)) * Decimal(repr(category_factor)) * Decimal(repr(partner_factor))
    return float(exact.quantize(Decimal("0.01"), ROUND_HALF_UP))


def premium_price(
    base_fee_eur: float, category: str | None, is_partner: bool, cfg: PricingConfig | None = None
) -> float:
    """A base-fee creator's price with no own multipliers: base fee × category factor ×
    partner factor, multiplied in exact decimals and rounded to cents half-up."""
    cfg = cfg or load_pricing()
    return offer_price(
        base_fee_eur, category_factor(category, cfg), partner_factor(is_partner, cfg)
    )


def format_share(fmt: str, main_platform: str | None, cfg: PricingConfig | None = None) -> float:
    """A deliverable format's share of the creator's price (#131): 1.0 for the main format of
    the creator's main platform (what the price buys), else the format's configured share."""
    deliverables = (cfg or load_pricing()).deliverables
    if main_platform is not None and deliverables.main.get(main_platform) == fmt:
        return 1.0
    return deliverables.formats[fmt].share


def deliverable_unit(price_eur: float, share: float) -> float:
    """One deliverable's price: the creator's price × the format's share, to cents half-up."""
    return offer_price(price_eur, share, 1.0)


def package_total(price_eur: float, lines: Iterable[tuple[float, int]]) -> float:
    """A creator's package (#131): Σ quantity × `deliverable_unit(price, share)` over the
    (share, quantity) lines, exact, to cents. `[(1.0, 1)]`, the default package, is the price."""
    units = (
        Decimal(repr(deliverable_unit(price_eur, share))) * quantity for share, quantity in lines
    )
    total = sum(units, Decimal(0))
    return float(total.quantize(Decimal("0.01"), ROUND_HALF_UP))


def term_factor_map(
    exclusivity: str,
    usage_rights: bool,
    peak_season: bool,
    saved: Mapping[str, float] | None = None,
    cfg: PricingConfig | None = None,
) -> dict[str, float]:
    """The factor of each set deal term (#131), keyed "exclusivity", "usage_rights",
    "peak_season", in that order. A factor in `saved` (saved with the deal) wins over the
    config's, so a changed config never reprices a deal that has them."""
    terms = (cfg or load_pricing()).deal_terms
    saved = saved or {}
    factors: dict[str, float] = {}
    if exclusivity != "none":
        factors["exclusivity"] = saved.get("exclusivity", terms.exclusivity[exclusivity])
    if usage_rights:
        factors["usage_rights"] = saved.get("usage_rights", terms.usage_rights)
    if peak_season:
        factors["peak_season"] = saved.get("peak_season", terms.peak_season)
    return factors


def term_lines(
    exclusivity: str,
    usage_rights: bool,
    peak_season: bool,
    cfg: PricingConfig | None = None,
    saved: Mapping[str, float] | None = None,
) -> list[tuple[str, float]]:
    """The deal terms that are set (#131), as (label, factor) in this order: exclusivity
    ("Exclusivity, 3 months"), usage rights, peak season. "none" sets no exclusivity."""
    factors = term_factor_map(exclusivity, usage_rights, peak_season, saved, cfg)
    labels = {
        "exclusivity": f"Exclusivity, {exclusivity.replace('_', ' ')}",
        "usage_rights": "Usage rights",
        "peak_season": "Peak season",
    }
    return [(labels[key], factor) for key, factor in factors.items()]


def apply_terms(amount_eur: float, factors: Iterable[float]) -> float:
    """The amount × every term factor (#131), multiplied in exact decimals and rounded to cents
    half-up once. No factors returns the amount."""
    exact = Decimal(repr(amount_eur))
    for factor in factors:
        exact *= Decimal(repr(factor))
    return float(exact.quantize(Decimal("0.01"), ROUND_HALF_UP))


def effective_cpm(price_eur: float, median_views_10: int) -> float:
    """The CPM a price works out to over the creator's median views, in cents. 0.0 without views."""
    if median_views_10 <= 0:
        return 0.0
    return cents(price_eur / median_views_10 * 1000)


def package_posts(quantities: Iterable[int]) -> int:
    """The posts a creator's package buys (#131): the sum of its deliverable quantities, each
    deliverable counting as one post whatever its format. A package with none (the standard
    package) is 1 post."""
    return max(sum(q for q in quantities if q > 0), 1)


def package_views(median_views_10: int, posts: int) -> int:
    """A creator's projected views (#131): the median views per post × the posts in its package.
    0 without views (unknown stays unknown: the CPM then says None, never divides by 0)."""
    if median_views_10 <= 0:
        return 0
    return median_views_10 * posts


def projected_views(views: Iterable[int]) -> int:
    """An offer's projected views (#131): the sum of its included creators' package views."""
    return sum(views)


def offer_cpm(total_eur: float, views: int) -> float | None:
    """The offer's CPM (#131): the creators' total over the projected views, in cents. None
    without views."""
    if views <= 0:
        return None
    return effective_cpm(total_eur, views)


def is_high_cpm(
    creator_cpm: float, offer_cpm: float | None, cfg: PricingConfig | None = None
) -> bool:
    """A creator's CPM is high for the reach (#131) at `selection.high_cpm_ratio` × the offer's
    CPM or more. Shown only: it never picks, prices or orders a creator. False with no offer CPM."""
    if offer_cpm is None:
        return False
    ratio = (cfg or load_pricing()).selection.high_cpm_ratio
    # Exact decimals, so 3 × 27.86 is 83.58 and not 83.58000000000001 (the mirror agrees).
    return Decimal(repr(creator_cpm)) >= Decimal(repr(ratio)) * Decimal(repr(offer_cpm))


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


def estimated_post_views(followers: int, is_story: bool, cfg: PricingConfig | None = None) -> int:
    """An Instagram item's estimated views when the export has none: followers × the post or
    story reach rate (`instagram_reach_rate`), rounded half up (#114)."""
    rate = (cfg or load_pricing()).instagram_reach_rate["story" if is_story else "post"]
    exact = Decimal(followers) * Decimal(repr(rate))
    return int(exact.quantize(Decimal(1), ROUND_HALF_UP))


def counter_budget(spend_eur: float, cfg: PricingConfig | None = None) -> float:
    """A counter-campaign's budget: the smallest step of `counter_budget_steps` at or above the
    rival's estimated spend. Above the top step, the spend rounded up to a multiple of it."""
    steps = sorted((cfg or load_pricing()).counter_budget_steps)
    for step in steps:
        if spend_eur <= step:
            return cents(step)
    top = steps[-1]
    return cents(math.ceil(spend_eur / top) * top)


def build_budget(spend_eur: float | None, tier: str, cfg: PricingConfig | None = None) -> float:
    """A Radar build's budget (#159): the `counter_budget` step at or above the campaign's
    estimated spend, never below the floor of the brand's budget tier. Unknown spend (None)
    gives the floor's step."""
    cfg = cfg or load_pricing()
    return counter_budget(max(spend_eur or 0.0, spend_floor(tier, cfg)), cfg)


def spend_floor(tier: str, cfg: PricingConfig | None = None) -> float:
    """A Radar campaign's spend estimate when none of its creators has a known price (#158):
    the floor of the campaign brand's budget tier. Shown as a floor, never as a measured spend."""
    return cents((cfg or load_pricing()).radar_spend_floor_eur[tier])
