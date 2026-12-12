import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from app.graphs.inbound import asking_brand, audit_exposures, expand_competitors, parse_brief
from app.models.schemas import (
    CompetitorExpansion,
    CreatorCreate,
    ExposureType,
    Organization,
    ParsedBrief,
    SponsorCreate,
)
from app.services.cache import JsonValue
from app.services.orgs import add_creator, add_sponsor, create_org
from app.services.severity import AskingBrand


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


# --- audit_exposures ---------------------------------------------------------------------

TODAY = date(2026, 12, 12)
PEPSI = AskingBrand("Pepsi", ("Pepsi Max",), ("Coca-Cola",), 60, ("alcohol",))
_posts = 0


def _creator(conn: sqlite3.Connection, org_id: int, name: str) -> int:
    return add_creator(conn, org_id, CreatorCreate(name=name))[0].id


def add_post(conn: sqlite3.Connection, creator_id: int, posted_at: datetime) -> int:
    global _posts
    _posts += 1
    cur = conn.execute(
        "INSERT INTO content_items (creator_id, platform, external_id, url, posted_at)"
        " VALUES (?, 'tiktok', ?, ?, ?)",
        (
            creator_id,
            f"v{_posts}",
            f"https://www.tiktok.com/@c/video/{_posts}",
            posted_at.isoformat(),
        ),
    )
    assert cur.lastrowid is not None
    return cur.lastrowid


def add_exposure(
    conn: sqlite3.Connection,
    creator_id: int,
    brand: str,
    category: str,
    type_: ExposureType,
    posted_at: datetime,
    confidence: float = 0.95,
) -> int:
    item = add_post(conn, creator_id, posted_at)
    cur = conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, confidence, posted_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (creator_id, item, brand, category, type_, confidence, posted_at.isoformat()),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def _days_ago(days: int) -> datetime:
    return datetime(2026, 12, 12, 12, 0) - timedelta(days=days)


def test_audit_marks_competitor_paid_post_as_hard_block(
    conn: sqlite3.Connection, org: Organization
) -> None:
    selly = _creator(conn, org.id, "Selly")
    exposure_id = add_exposure(conn, selly, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    audits = audit_exposures(conn, org.id, [selly], PEPSI, TODAY, "")
    assert audits[selly].severity == "hard_block"
    first = audits[selly].findings[0].exposure
    assert first is not None
    assert first.id == exposure_id
    assert first.evidence_url.startswith("https://www.tiktok.com/")


def test_audit_returns_every_creator(conn: sqlite3.Connection, org: Organization) -> None:
    quiet = _creator(conn, org.id, "Quiet")
    audits = audit_exposures(conn, org.id, [quiet], PEPSI, TODAY, "")
    assert audits[quiet].severity == "clean"
    assert audits[quiet].findings == []
    assert audit_exposures(conn, org.id, [], PEPSI, TODAY, "") == {}


def test_audit_sorts_findings_worst_first(conn: sqlite3.Connection, org: Organization) -> None:
    c = _creator(conn, org.id, "Mixed")
    add_exposure(conn, c, "Pepsi", "soft_drinks", "paid_ad", _days_ago(1))
    add_exposure(conn, c, "Coca-Cola", "soft_drinks", "organic_visual", _days_ago(2))
    add_exposure(conn, c, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(30))
    add_exposure(conn, c, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(10))
    add_exposure(conn, c, "Glovo", "food_delivery", "paid_ad", _days_ago(3))
    audit = audit_exposures(conn, org.id, [c], PEPSI, TODAY, "")[c]
    assert [f.severity for f in audit.findings] == [
        "hard_block",
        "hard_block",
        "soft_warning",
        "prior_partner",
    ]
    assert "10 days ago" in audit.findings[0].reason


def test_audit_is_one_query(conn: sqlite3.Connection, org: Organization) -> None:
    ids = [_creator(conn, org.id, n) for n in ("A", "B", "C")]
    for i in ids:
        add_exposure(conn, i, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        audits = audit_exposures(conn, org.id, ids, PEPSI, TODAY, "")
    finally:
        conn.set_trace_callback(None)
    assert len(audits) == 3
    reads = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len([s for s in reads if "brand_exposures" in s]) == 1


def test_audit_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    theirs = _creator(conn, other.id, "Theirs")
    add_exposure(conn, theirs, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    audits = audit_exposures(conn, org.id, [theirs], PEPSI, TODAY, "")
    assert audits[theirs].severity == "clean"
    assert audits[theirs].findings == []


def test_asking_brand_from_expansion_override_and_unknown() -> None:
    brief = ParsedBrief.model_validate(_brief())
    expansion = CompetitorExpansion(
        category="soft_drinks",
        competitors=["Coca-Cola", "Fanta"],
        adjacent_categories=[],
        cooldown_days=45,
        name_variants=["Pepsi Max"],
    )
    asking = asking_brand(brief, expansion)
    assert asking == AskingBrand("Pepsi", ("Pepsi Max",), ("Coca-Cola", "Fanta"), 45, ("alcohol",))
    assert asking_brand(brief, expansion, ["Wolt"]).competitors == ("Wolt",)
    unknown = asking_brand(brief, None)
    assert unknown.competitors == ()
    assert unknown.name_variants == ()
    assert unknown.cooldown_days == 60
    with pytest.raises(ValueError, match="the brief needs a brand"):
        asking_brand(ParsedBrief.model_validate(_brief(brand=None)), expansion)
