"""One creator's price and how it was built, for offers, the Radar and the pricing editor.
Every figure comes from `pricing.py`; this module picks the inputs: the creator's rules
(`CreatorTerms`), the brand asking and the organization's pricing config."""

import sqlite3
from dataclasses import dataclass

from app.config import PricingConfig, load_pricing
from app.models.schemas import PriceBuild
from app.services.creators import CreatorTerms
from app.services.orgs import find_sponsor
from app.services.pricing import (
    category_part,
    creator_cpm,
    effective_cpm,
    offer_price,
    partner_factor,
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


def org_pricing(conn: sqlite3.Connection, org_id: int) -> PricingConfig:
    """The organization's pricing config. Until organizations can save their own rules, every
    organization uses `pricing.yaml`."""
    del conn, org_id
    return load_pricing()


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
    """base × category multiplier × partner factor. The base is the fixed base fee, else
    views / 1000 × the creator's CPM (their own, else the tier's). `cpm_eur` is that CPM while
    the multipliers come to 1 on a CPM creator, else the CPM the price works out to over the
    creator's views, so the card's CPM stays true."""
    factor, source = category_part(brand.category, terms.category_factors, cfg)
    partner = partner_factor(brand.is_partner, cfg)
    if terms.base_fee_eur is not None:
        base = terms.base_fee_eur
        base_cpm = None
    else:
        base_cpm = creator_cpm(median_views_10, default_cpm_eur, cfg)
        base = median_views_10 / 1000 * base_cpm
    price = offer_price(base, factor, partner)
    build = PriceBuild(
        mode="premium" if base_cpm is None else "cpm",
        base_eur=offer_price(base, 1.0, 1.0),
        base_cpm_eur=base_cpm,
        category=brand.category,
        category_factor=factor,
        factor_source=source,
        partner_factor=partner,
    )
    if base_cpm is not None and factor * partner == 1:
        return CreatorPrice(base_cpm, price, build)
    return CreatorPrice(effective_cpm(price, median_views_10), price, build)
