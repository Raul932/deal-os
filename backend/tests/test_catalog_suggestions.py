"""Catalog suggestions from the Chrome file and the model (#162)."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.models.schemas import Organization, SponsorCreate, SuggestionApproval
from app.services.brand_contacts import import_contacts
from app.services.cache import JsonValue
from app.services.catalog_suggestions import (
    MissingCategoryError,
    SuggestionNotFoundError,
    approve_suggestion,
    dismiss_suggestion,
    display_brand,
    import_suggestions,
    import_suggestions_file,
    list_suggestions,
    suggest_for_brands,
    suggestions_file,
)
from app.services.llm import LlmConfigError
from app.services.orgs import SponsorExistsError, UnknownCategoryError, add_sponsor, find_sponsor
from tests.test_sponsors_api import ScriptedClient

TODAY = date(2026, 12, 13)

SMILE: dict[str, JsonValue] = {
    "brand": "Smile Provide",
    "category": "beauty",
    "competitors": ["Spotlight Oral Care", "Snow", "Smile Provide"],
    "reason": "Teeth whitening sold online in Romania",
    "suggestedAt": "2026-12-12",
}
ROCHE: dict[str, JsonValue] = {
    "brand": "La Roche-Posay",
    "category": None,
    "competitors": ["Vichy", "CeraVe"],
    "reason": "Pharmacy skincare",
    "suggestedAt": "2026-12-12",
}
FEETZ: dict[str, JsonValue] = {
    "category": "fashion",
    "competitors": ["Happy Socks", "Bonami"],
    "adjacent_categories": [],
    "cooldown_days": 60,
    "name_variants": ["feetzandco", "Feetz & Co", "Feetz"],
}


def contact(brand: str, handles: list[str]) -> dict[str, JsonValue]:
    return {
        "brand": brand,
        "handles": list[JsonValue](handles),
        "value": f"hello@{brand.lower().replace(' ', '')}.ro",
        "kind": "generic",
        "sourceUrl": "https://example.ro/contact",
        "foundAt": "2026-12-12",
    }


def campaign(conn: sqlite3.Connection, org_id: int, brand: str, current: bool = True) -> None:
    conn.execute(
        "INSERT INTO campaigns (org_id, brand, category, creator_ids_json, first_seen,"
        " last_seen, est_spend_eur, is_current) VALUES (?, ?, 'uncategorized', '[]',"
        " '2026-12-01', '2026-12-10', 0, ?)",
        (org_id, brand, int(current)),
    )
    conn.commit()


def seed(conn: sqlite3.Connection, org: Organization) -> list[str]:
    warnings: list[str] = []
    import_contacts(conn, org.id, [contact("Smile Provide", ["@getsmileprovide"])], warnings)
    import_suggestions(conn, org.id, [SMILE, ROCHE], warnings)
    return warnings


def test_import_takes_handles_as_name_variants(conn: sqlite3.Connection, org: Organization) -> None:
    assert seed(conn, org) == []
    smile, roche = sorted(list_suggestions(conn, org.id), key=lambda s: s.brand, reverse=True)
    assert smile.brand == "Smile Provide"
    assert smile.name_variants == ["Smile Provide", "getsmileprovide"]
    assert smile.competitors == ["Spotlight Oral Care", "Snow"]
    assert (smile.category, smile.source, smile.suggested_at) == (
        "beauty",
        "chrome",
        date(2026, 12, 12),
    )
    assert smile.reason == "Teeth whitening sold online in Romania"
    assert (roche.category, roche.name_variants) == (None, ["La Roche-Posay"])


def test_import_skips_bad_rows_and_unknown_categories(
    conn: sqlite3.Connection, org: Organization
) -> None:
    warnings: list[str] = []
    rows: list[JsonValue] = [
        {"brand": " ", "competitors": ["A"]},
        {"brand": "NoRivals", "competitors": []},
        "not an object",
        {"brand": "Odd", "category": "space_travel", "competitors": ["Even"]},
    ]
    assert import_suggestions(conn, org.id, rows, warnings) == 1
    assert len(warnings) == 3
    [odd] = list_suggestions(conn, org.id)
    assert (odd.brand, odd.category, odd.suggested_at) == ("Odd", None, None)


def test_reimport_keeps_a_dismissed_or_approved_status(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed(conn, org)
    by_brand = {s.brand: s for s in list_suggestions(conn, org.id)}
    assert dismiss_suggestion(conn, org.id, by_brand["La Roche-Posay"].id)
    approve_suggestion(conn, org.id, by_brand["Smile Provide"].id, SuggestionApproval())
    import_suggestions(conn, org.id, [SMILE, ROCHE], [])
    assert list_suggestions(conn, org.id) == []


def test_file_import(conn: sqlite3.Connection, org: Organization) -> None:
    assert import_suggestions_file(conn, org.id, []) == 0
    path: Path = suggestions_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([SMILE, ROCHE]), encoding="utf-8")
    assert import_suggestions_file(conn, org.id, []) == 2


def test_list_hides_catalog_brands_and_links_campaigns_first(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed(conn, org)
    import_suggestions(
        conn,
        org.id,
        [{"brand": "Aaa Brand", "competitors": ["Bbb"]}, {"brand": "Persil", "competitors": ["X"]}],
        [],
    )
    add_sponsor(conn, org.id, SponsorCreate(brand="Persil", category="grocery_retail"))
    campaign(conn, org.id, "getsmileprovide")
    campaign(conn, org.id, "larocheposay")
    campaign(conn, org.id, "aaabrand", current=False)
    found = list_suggestions(conn, org.id)
    assert [(s.brand, s.campaign_brand) for s in found] == [
        ("La Roche-Posay", "larocheposay"),
        ("Smile Provide", "getsmileprovide"),
        ("Aaa Brand", None),
    ]


def test_approve_adds_the_brand_with_competitors_and_handles(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed(conn, org)
    smile = next(s for s in list_suggestions(conn, org.id) if s.brand == "Smile Provide")
    sponsor = approve_suggestion(conn, org.id, smile.id, SuggestionApproval())
    assert (sponsor.brand, sponsor.category) == ("Smile Provide", "beauty")
    assert sponsor.competitors == ["Spotlight Oral Care", "Snow"]
    assert sponsor.name_variants == ["Smile Provide", "getsmileprovide"]
    assert sponsor.notes == "Teeth whitening sold online in Romania"
    found = find_sponsor(conn, org.id, "getsmileprovide")
    assert found is not None and found.brand == "Smile Provide"
    with pytest.raises(SuggestionNotFoundError):
        approve_suggestion(conn, org.id, smile.id, SuggestionApproval())


def test_approve_needs_a_known_category(conn: sqlite3.Connection, org: Organization) -> None:
    seed(conn, org)
    roche = next(s for s in list_suggestions(conn, org.id) if s.brand == "La Roche-Posay")
    with pytest.raises(MissingCategoryError):
        approve_suggestion(conn, org.id, roche.id, SuggestionApproval())
    with pytest.raises(UnknownCategoryError):
        approve_suggestion(conn, org.id, roche.id, SuggestionApproval(category="space"))
    sponsor = approve_suggestion(
        conn, org.id, roche.id, SuggestionApproval(brand=" La Roche Posay ", category="beauty")
    )
    assert sponsor.brand == "La Roche Posay"
    assert sponsor.name_variants == ["La Roche Posay", "La Roche-Posay"]


def test_approve_refuses_a_catalog_brand_and_drops_claimed_variants(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed(conn, org)
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Smiley", category="beauty", name_variants=["getsmileprovide"]),
    )
    smile = next(s for s in list_suggestions(conn, org.id) if s.brand == "Smile Provide")
    with pytest.raises(SponsorExistsError):
        approve_suggestion(conn, org.id, smile.id, SuggestionApproval(brand="Smiley"))
    sponsor = approve_suggestion(conn, org.id, smile.id, SuggestionApproval())
    assert sponsor.name_variants == ["Smile Provide"]


def test_dismiss_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    seed(conn, org)
    [first, *_] = list_suggestions(conn, org.id)
    assert not dismiss_suggestion(conn, org.id + 1, first.id)
    assert dismiss_suggestion(conn, org.id, first.id)
    assert not dismiss_suggestion(conn, org.id, first.id)


def test_display_brand_prefers_a_name_over_a_handle() -> None:
    assert display_brand("feetzandco", ["feetzandco", "Feetz & Co"]) == "Feetz & Co"
    assert display_brand("feetzandco", ["feetz.co"]) == "feetzandco"


def test_model_suggests_for_uncovered_brands_only(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed(conn, org)
    add_sponsor(conn, org.id, SponsorCreate(brand="Wolt", category="food_delivery"))
    client = ScriptedClient(FEETZ)
    made, failed = suggest_for_brands(
        conn, org.id, ["Wolt", "getsmileprovide", "feetzandco", "feetzandco"], client, TODAY
    )
    assert (made, failed) == (1, 0)
    assert client.users == ["feetzandco"]
    feetz = next(s for s in list_suggestions(conn, org.id) if s.source == "model")
    assert feetz.brand == "Feetz & Co"
    assert feetz.name_variants == ["Feetz & Co", "feetzandco", "Feetz"]
    assert feetz.competitors == ["Happy Socks", "Bonami"]
    assert (feetz.category, feetz.suggested_at) == ("fashion", TODAY)
    # A dismissed model suggestion still covers its handle: no second call.
    assert dismiss_suggestion(conn, org.id, feetz.id)
    assert suggest_for_brands(conn, org.id, ["feetzandco"], client, TODAY) == (0, 0)
    assert client.users == ["feetzandco"]


def test_model_errors_are_counted_not_raised(conn: sqlite3.Connection, org: Organization) -> None:
    client = ScriptedClient(LlmConfigError("no key"))
    assert suggest_for_brands(conn, org.id, ["feetzandco"], client, TODAY) == (0, 1)
    assert list_suggestions(conn, org.id) == []
