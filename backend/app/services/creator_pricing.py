"""One creator's price and how it was built, for offers, the Radar and the pricing editor.
Every figure comes from `pricing.py`; this module picks the inputs: the creator's rules
(`CreatorTerms`), the brand asking and the organization's pricing config."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from app.config import BrandFactorConfig, PricingConfig, load_categories, load_pricing
from app.models.schemas import (
    CategoryPrice,
    CreatorPricing,
    CreatorPricingDraft,
    PriceBuild,
    PricingRules,
    PricingRulesView,
)
from app.services.creators import CreatorTerms, check_rules, creator_terms
from app.services.orgs import find_sponsor
from app.services.pricing import (
    category_part,
    creator_cpm,
    effective_cpm,
    offer_price,
    partner_factor,
    starting_fee,
)


@dataclass(frozen=True)
class BrandPricing:
    """What a creator's price depends on beyond their own rules: the brand's category and
    whether the brand is one of the org's ecosystem partners."""

    category: str | None
    is_partner: bool


NO_BRAND = BrandPricing(None, False)


def brand_pricing(
    conn: sqlite3.Connection, org_id: int, brand: str | None, category: str | None
) -> BrandPricing:
    """The brand's pricing context. The partner flag comes from the org's sponsor catalog,
    found under any spelling or name variant; a brand not in the catalog is no partner."""
    sponsor = find_sponsor(conn, org_id, brand) if brand else None
    return BrandPricing(category, bool(sponsor and sponsor.is_ecosystem_partner))


def _yaml_rules(cfg: PricingConfig) -> PricingRules:
    factors = cfg.brand_factor
    return PricingRules(
        other_factor=factors.default,
        partner_factor=factors.ecosystem_partner,
        category_factors=dict(factors.by_category),
    )


def get_pricing_rules(conn: sqlite3.Connection, org_id: int) -> PricingRules:
    """The organization's saved default multipliers, else those of `pricing.yaml`."""
    row = conn.execute(
        "SELECT pricing_rules_json FROM organizations WHERE id = ?", (org_id,)
    ).fetchone()
    if row is None or row["pricing_rules_json"] is None:
        return _yaml_rules(load_pricing())
    return PricingRules.model_validate_json(row["pricing_rules_json"])


def pricing_rules_view(conn: sqlite3.Connection, org_id: int) -> PricingRulesView:
    """The organization's rules and every shared category, for the Setup editor."""
    rules = get_pricing_rules(conn, org_id)
    return PricingRulesView(**rules.model_dump(), categories=list(load_categories()))


def set_pricing_rules(conn: sqlite3.Connection, org_id: int, rules: PricingRules) -> PricingRules:
    """Saves the organization's default multipliers; the next offer run and the Radar use
    them, saved offers keep their prices. Categories are stored in categories.yaml order.
    Raises ValueError for a new category that is not in categories.yaml; a saved one that has
    since left it is dropped."""
    known = load_categories()
    saved = get_pricing_rules(conn, org_id).category_factors
    for name in rules.category_factors:
        if name not in known and name not in saved:  # a stale saved one is dropped, not rejected
            raise ValueError(f"Unknown category: {name}")
    stored = PricingRules(
        other_factor=rules.other_factor,
        partner_factor=rules.partner_factor,
        category_factors={
            c: rules.category_factors[c] for c in known if c in rules.category_factors
        },
    )
    conn.execute(
        "UPDATE organizations SET pricing_rules_json = ? WHERE id = ?",
        (stored.model_dump_json(), org_id),
    )
    conn.commit()
    return stored


def org_pricing(conn: sqlite3.Connection, org_id: int) -> PricingConfig:
    """`pricing.yaml` with the organization's own default multipliers, when it saved any."""
    cfg = load_pricing()
    rules = get_pricing_rules(conn, org_id)
    factors = BrandFactorConfig(
        default=rules.other_factor,
        ecosystem_partner=rules.partner_factor,
        by_category=dict(rules.category_factors),
    )
    return cfg.model_copy(update={"brand_factor": factors})


@dataclass(frozen=True)
class CreatorPrice:
    cpm_eur: float
    price_eur: float
    build: PriceBuild


def price_creator(
    median_views_10: int,
    default_cpm_eur: float | None,
    terms: CreatorTerms,
    brand: BrandPricing,
    cfg: PricingConfig,
) -> CreatorPrice:
    """base fee × category multiplier × partner factor. Every creator is priced from a base
    fee: their own, else `starting_fee` (their old views × CPM price, in whole euros) until one
    is set. `cpm_eur` is the CPM the price works out to over the creator's views, shown only."""
    factor, source = category_part(brand.category, terms.category_factors, cfg)
    partner = partner_factor(brand.is_partner, cfg)
    base = (
        terms.base_fee_eur
        if terms.base_fee_eur is not None
        else starting_fee(median_views_10, default_cpm_eur, cfg)
    )
    price = offer_price(base, factor, partner)
    build = PriceBuild(
        mode="premium",
        base_eur=offer_price(base, 1.0, 1.0),
        base_cpm_eur=None,
        category=brand.category,
        category_factor=factor,
        factor_source=source,
        partner_factor=partner,
    )
    return CreatorPrice(effective_cpm(price, median_views_10), price, build)


def pricing_view(
    views: int | None,
    default_cpm_eur: float | None,
    terms: CreatorTerms,
    extra: Sequence[str],
    cfg: PricingConfig,
) -> CreatorPricing:
    """The pricing editor's view of one creator: the base, and one row per category that has
    a rule (the organization's own defaults, the creator's own multipliers and refusals) or
    that the editor added (`extra`), in categories.yaml order. Prices carry no partner
    discount. Every creator is priced from a base fee: their own, else `starting_fee` on
    their median views; a creator with neither has no base and no prices yet."""
    categories = load_categories()
    tier_cpm = creator_cpm(views, None, cfg) if views is not None else None
    cpm: float | None = None
    base: float | None = terms.base_fee_eur
    if base is None and views is not None:
        base = starting_fee(views, default_cpm_eur, cfg)
    base_eur = base

    factors = cfg.brand_factor
    wanted = {
        *factors.by_category,
        *terms.category_factors,
        *terms.refused_categories,
        *extra,
    }
    listed: list[CategoryPrice] = []
    for category in categories:
        if category not in wanted:
            continue
        refused = category in terms.refused_categories
        own = terms.category_factors.get(category)
        factor, _ = category_part(category, terms.category_factors, cfg)
        listed.append(
            CategoryPrice(
                category=category,
                default_factor=factors.by_category.get(category, factors.default),
                own_factor=own,
                refused=refused,
                price_eur=None if refused or base is None else offer_price(base, factor, 1.0),
            )
        )
    return CreatorPricing(
        mode="premium",
        base_eur=base_eur,
        cpm_eur=cpm,
        tier_cpm_eur=tier_cpm,
        other_factor=factors.default,
        partner_factor=factors.ecosystem_partner,
        listed=listed,
        categories=list(categories),
    )


def preview_pricing(
    conn: sqlite3.Connection, org_id: int, creator_id: int, draft: CreatorPricingDraft
) -> CreatorPricing | None:
    """The pricing view for unsaved rules, on the creator's stored median views. Saves
    nothing. None for a creator outside the organization. Raises ValueError for an unknown
    category, a category both refused and multiplied, or a base fee on without a fee."""
    row = conn.execute(
        "SELECT * FROM creators WHERE id = ? AND org_id = ?", (creator_id, org_id)
    ).fetchone()
    if row is None:
        return None
    if draft.is_premium and draft.base_fee_eur is None:
        raise ValueError("A premium creator needs a base fee above 0")
    refused = list(dict.fromkeys(draft.refused_categories))
    saved = creator_terms(row)
    stored = [*saved.refused_categories, *saved.category_factors]
    check_rules(refused, draft.category_factors, stored)
    known = {*load_categories(), *stored}
    for name in draft.extra_categories:
        if name not in known:
            raise ValueError(f"Unknown category: {name}")
    terms = CreatorTerms(
        draft.base_fee_eur if draft.is_premium else None,
        tuple(refused),
        dict(draft.category_factors),
    )
    return pricing_view(
        row["median_views_10"],
        draft.default_cpm_eur,
        terms,
        draft.extra_categories,
        org_pricing(conn, org_id),
    )
