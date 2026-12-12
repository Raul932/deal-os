"""The organization's default price multipliers (#117): GET/PUT /api/pricing-rules, and that
offers, the Radar and the profile price with them."""

import sqlite3
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import CreatorCreate, Organization, PricingRules
from app.services.creator_pricing import (
    BrandPricing,
    get_pricing_rules,
    org_pricing,
    price_creator,
    set_pricing_rules,
)
from app.services.creators import CreatorTerms
from app.services.orgs import add_creator, create_org

YAML_FACTORS = {"betting": 1.8, "beer": 1.4, "energy_drinks": 1.15}
FEE_TERMS = CreatorTerms(15000.0, (), {})


@dataclass
class World:
    org_a: Organization
    org_b: Organization
    creator: int  # in org_a, fixed base fee 15,000


@pytest.fixture
def world(conn: sqlite3.Connection, org: Organization) -> World:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Fee Creator"))
    conn.execute(
        "UPDATE creators SET is_premium = 1, base_fee_eur = 15000 WHERE id = ?", (creator.id,)
    )
    conn.commit()
    return World(org, create_org(conn, "Org B"), creator.id)


def _h(org: Organization) -> dict[str, str]:
    return {"X-Org-Id": str(org.id)}


def _put(client: TestClient, org: Organization, body: object):
    return client.put("/api/pricing-rules", json=body, headers=_h(org))


def _rules(other: float = 1.0, partner: float = 0.9, **factors: float) -> dict[str, object]:
    return {"other_factor": other, "partner_factor": partner, "category_factors": factors}


def _profile_rows(client: TestClient, world: World) -> dict[str, dict[str, object]]:
    p = client.get(f"/api/creators/{world.creator}", headers=_h(world.org_a)).json()["pricing"]
    return {r["category"]: r for r in p["listed"]}


def test_get_defaults_come_from_the_config(client: TestClient, world: World) -> None:
    got = client.get("/api/pricing-rules", headers=_h(world.org_a)).json()
    assert (got["other_factor"], got["partner_factor"]) == (1.0, 0.9)
    assert got["category_factors"] == YAML_FACTORS
    assert len(got["categories"]) == 25


def test_put_then_get_and_other_org_is_untouched(client: TestClient, world: World) -> None:
    r = _put(client, world.org_a, _rules(1.1, 0.8, betting=2.0, beer=1.4))
    assert r.status_code == 200, r.text
    assert (r.json()["other_factor"], r.json()["partner_factor"]) == (1.1, 0.8)
    assert r.json()["category_factors"] == {"beer": 1.4, "betting": 2.0}
    assert len(r.json()["categories"]) == 25
    got = client.get("/api/pricing-rules", headers=_h(world.org_a)).json()
    assert got == r.json()
    other = client.get("/api/pricing-rules", headers=_h(world.org_b)).json()
    assert other["category_factors"] == YAML_FACTORS
    assert other["partner_factor"] == 0.9


@pytest.mark.parametrize(
    "body",
    [
        _rules(casino=2.0),
        _rules(betting=0.0),
        _rules(betting=0.005),
        _rules(partner=11.0),
        _rules(other=0.0),
        {**_rules(betting=2.0), "categories": ["betting"]},
        {"other_factor": 1.0, "category_factors": {}},
    ],
)
def test_put_bad_rules_is_422_and_saves_nothing(
    client: TestClient, world: World, body: object
) -> None:  # Review Focus 2
    assert _put(client, world.org_a, body).status_code == 422
    got = client.get("/api/pricing-rules", headers=_h(world.org_a)).json()
    assert got["category_factors"] == YAML_FACTORS


def test_unknown_category_names_it(client: TestClient, world: World) -> None:
    r = _put(client, world.org_a, _rules(casino=2.0))
    assert r.json()["detail"] == "Unknown category: casino"


def test_categories_are_stored_in_categories_order(conn: sqlite3.Connection, world: World) -> None:
    set_pricing_rules(
        conn,
        world.org_a.id,
        PricingRules(
            other_factor=1, partner_factor=0.9, category_factors={"spirits": 2, "beer": 3}
        ),
    )
    assert list(get_pricing_rules(conn, world.org_a.id).category_factors) == ["beer", "spirits"]


def test_org_rules_move_the_profile_prices(client: TestClient, world: World) -> None:
    assert _profile_rows(client, world)["betting"]["price_eur"] == 27000.0
    assert _put(client, world.org_a, _rules(betting=2.0)).status_code == 200
    rows = _profile_rows(client, world)
    assert (rows["betting"]["default_factor"], rows["betting"]["price_eur"]) == (2.0, 30000.0)
    assert set(rows) == {"betting"}  # beer and energy drinks have no default any more


def test_org_rules_move_an_offer_price(conn: sqlite3.Connection, org: Organization) -> None:
    set_pricing_rules(
        conn,
        org.id,
        PricingRules(other_factor=1, partner_factor=0.9, category_factors={"betting": 2}),
    )
    got = price_creator(
        0, None, FEE_TERMS, BrandPricing("betting", False), org_pricing(conn, org.id)
    )
    assert got.price_eur == 30000.0
    assert (got.build.category_factor, got.build.factor_source) == (2.0, "org")


def test_org_partner_discount_moves_an_offer_price(
    conn: sqlite3.Connection, org: Organization
) -> None:
    set_pricing_rules(
        conn, org.id, PricingRules(other_factor=1, partner_factor=0.5, category_factors={})
    )
    got = price_creator(0, None, FEE_TERMS, BrandPricing("cars", True), org_pricing(conn, org.id))
    assert (got.price_eur, got.build.partner_factor) == (7500.0, 0.5)


def test_removed_category_falls_back_to_other(conn: sqlite3.Connection, org: Organization) -> None:
    set_pricing_rules(
        conn, org.id, PricingRules(other_factor=1.2, partner_factor=0.9, category_factors={})
    )
    got = price_creator(
        0, None, FEE_TERMS, BrandPricing("betting", False), org_pricing(conn, org.id)
    )
    assert got.price_eur == 18000.0
    assert (got.build.category_factor, got.build.factor_source) == (1.2, "default")


def test_a_creators_own_multiplier_still_wins(conn: sqlite3.Connection, org: Organization) -> None:
    set_pricing_rules(
        conn,
        org.id,
        PricingRules(other_factor=1, partner_factor=0.9, category_factors={"betting": 2}),
    )
    terms = CreatorTerms(15000.0, (), {"betting": 5.0})
    got = price_creator(0, None, terms, BrandPricing("betting", False), org_pricing(conn, org.id))
    assert (got.price_eur, got.build.factor_source) == (75000.0, "creator")


def test_no_saved_rules_is_the_yaml(conn: sqlite3.Connection, org: Organization) -> None:
    cfg = org_pricing(conn, org.id)
    assert cfg.brand_factor.by_category == YAML_FACTORS
    assert (cfg.brand_factor.default, cfg.brand_factor.ecosystem_partner) == (1.0, 0.9)


def test_a_stale_saved_category_does_not_block_the_next_save(
    client: TestClient, conn: sqlite3.Connection, world: World
) -> None:  # review S1
    conn.execute(
        "UPDATE organizations SET pricing_rules_json = ? WHERE id = ?",
        (_json(_rules(casino=2.0, beer=1.5)), world.org_a.id),
    )
    conn.commit()
    got = client.get("/api/pricing-rules", headers=_h(world.org_a)).json()
    assert "casino" in got["category_factors"]
    r = _put(client, world.org_a, _rules(1.1, 0.9, casino=2.0, beer=1.6))
    assert r.status_code == 200
    assert r.json()["category_factors"] == {"beer": 1.6}  # the stale one is dropped
    assert _put(client, world.org_a, _rules(casino=2.0)).status_code == 422  # not saved now


def _json(body: dict[str, object]) -> str:
    import json

    return json.dumps(body)
