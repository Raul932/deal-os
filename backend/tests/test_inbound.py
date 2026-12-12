import json
import sqlite3

from app.graphs.inbound import expand_competitors, parse_brief
from app.models.schemas import Organization, SponsorCreate
from app.services.cache import JsonValue
from app.services.orgs import add_sponsor, create_org


class FakeClient:
    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = json.dumps(answer)
        self.calls: list[tuple[str, str]] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls.append((system, user))
        return self.answer


def _brief(**fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "brand": "Pepsi",
        "category": "soft_drinks",
        "budget_eur": 40000,
        "target_age_bands": ["13-17", "18-24"],
        "target_countries": ["RO"],
        "objectives": [],
        "mandatory_messages": [],
        "exclusions": ["alcohol"],
        "timeline": None,
    }
    return base | fields


def _pepsi(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Pepsi",
            category="soft_drinks",
            competitors=["Coca-Cola"],
            cooldown_days=60,
            name_variants=["Pepsi Max"],
        ),
    )


def test_expand_known_brand_from_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    found = expand_competitors(conn, org.id, "pepsi")
    assert found is not None
    assert found.competitors == ["Coca-Cola"]
    assert found.cooldown_days == 60
    assert found.category == "soft_drinks"
    assert expand_competitors(conn, org.id, "Pepsi Max") is not None
    assert expand_competitors(conn, org.id, "PEPSI") is not None


def test_expand_folds_diacritics(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Ursus Brașov", category="beer"))
    assert expand_competitors(conn, org.id, "ursus brasov") is not None


def test_expand_unknown_or_missing_brand_is_none(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    assert expand_competitors(conn, org.id, "Zzz Cola") is None
    assert expand_competitors(conn, org.id, None) is None


def test_expand_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    other = create_org(conn, "Other Org")
    assert expand_competitors(conn, other.id, "Pepsi") is None


def test_parse_uses_catalog_spelling_and_category(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    fake = FakeClient(_brief(brand="PEPSI", category="beverages"))
    brief = parse_brief(conn, org.id, "Buget: 40.000 EUR", client=fake)
    assert brief.brand == "Pepsi"
    assert brief.category == "soft_drinks"


def test_parse_drops_category_outside_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    unknown = parse_brief(
        conn, org.id, "brief one", client=FakeClient(_brief(brand="Zzz", category="beverages"))
    )
    assert unknown.category is None
    kept = parse_brief(
        conn, org.id, "brief two", client=FakeClient(_brief(brand="Zzz", category="soft_drinks"))
    )
    assert kept.category == "soft_drinks"


def test_parse_uppercases_countries_and_keeps_nulls(
    conn: sqlite3.Connection, org: Organization
) -> None:
    fake = FakeClient(_brief(target_countries=["ro", "it"], budget_eur=None))
    brief = parse_brief(conn, org.id, "brief", client=fake)
    assert brief.target_countries == ["RO", "IT"]
    assert brief.budget_eur is None


def test_parse_prompt_lists_org_categories(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    fake = FakeClient(_brief())
    parse_brief(conn, org.id, "brief", client=fake)
    system = fake.calls[0][0]
    assert "soft_drinks" in system
    assert "{categories}" not in system


def test_parse_drops_budget_not_stated_in_euros(
    conn: sqlite3.Connection, org: Organization
) -> None:
    ron = parse_brief(
        conn, org.id, "Buget: 200.000 RON", client=FakeClient(_brief(budget_eur=40000))
    )
    assert ron.budget_eur is None
    guessed = parse_brief(
        conn, org.id, "about 40k for the campaign", client=FakeClient(_brief(budget_eur=40000))
    )
    assert guessed.budget_eur is None
    for text in ("Buget: 40.000 EUR", "Budget €40,000", "40k euro", "EUR 40.000"):
        found = parse_brief(conn, org.id, text, client=FakeClient(_brief(budget_eur=40000)))
        assert found.budget_eur == 40000, text


def test_product_line_brand_matches_catalog_sponsor(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    brief = parse_brief(
        conn, org.id, "Launch Pepsi Max Zero", client=FakeClient(_brief(brand="Pepsi Max Zero"))
    )
    assert brief.brand == "Pepsi"
    found = expand_competitors(conn, org.id, "Pepsi Max Zero")
    assert found is not None
    assert found.competitors == ["Coca-Cola"]
    assert expand_competitors(conn, org.id, "Pepsiko") is None


def test_parse_rejects_country_names(conn: sqlite3.Connection, org: Organization) -> None:
    import pytest

    from app.services.llm import LlmValidationError

    with pytest.raises(LlmValidationError):
        parse_brief(conn, org.id, "brief", client=FakeClient(_brief(target_countries=["Romania"])))
