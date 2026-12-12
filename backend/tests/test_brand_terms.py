import csv
import sqlite3

from app.config import SEED_DIR
from app.models.schemas import Organization, SponsorCreate
from app.services.detection import (
    Brand,
    BrandTerm,
    find_brand_hits,
    load_brand_terms,
    load_disclosure_terms,
    org_brands,
)
from app.services.orgs import add_sponsor, create_org


def _catalog_brands() -> list[str]:
    with (SEED_DIR / "brands.csv").open(encoding="utf-8", newline="") as f:
        return [row["brand"] for row in csv.DictReader(f)]


def test_every_brand_has_a_row() -> None:
    terms = load_brand_terms()
    named = {t.brand for t in terms if t.match != "exclude"}
    missing = [b for b in _catalog_brands() if b not in named]
    assert missing == []


def test_no_unknown_brand() -> None:
    known = set(_catalog_brands())
    unknown = sorted({t.brand for t in load_brand_terms()} - known)
    assert unknown == []


def test_ambiguous_names_are_not_plain_words() -> None:
    ambiguous = {"hell", "orange", "apple", "bolt", "profi", "penny"}
    plain = [
        t
        for t in load_brand_terms()
        if t.match == "word" and t.brand.lower() in ambiguous and t.term.lower() == t.brand.lower()
    ]
    assert plain == []


def test_disclosure_terms_load() -> None:
    terms = {t.term: t for t in load_disclosure_terms()}
    assert (terms["#ad"].strength, terms["#ad"].match) == ("strong", "anywhere")
    assert (terms["publicitate"].strength, terms["publicitate"].match) == ("strong", "label")
    assert (terms["cod de reducere"].strength, terms["cod de reducere"].match) == (
        "weak",
        "anywhere",
    )
    assert "isSponsored=true" not in terms
    assert "în parteneriat cu" not in terms
    assert "folosiți codul" not in terms


def test_org_brands(conn: sqlite3.Connection, org: Organization) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Pepsi", category="soft_drinks", name_variants=["Pepsi Twist"]),
    )
    add_sponsor(conn, org.id, SponsorCreate(brand="Local Shop", category="grocery_retail"))
    file_terms = load_brand_terms()
    brands = {b.name: b for b in org_brands(conn, org.id, file_terms)}

    pepsi = brands["Pepsi"]
    assert pepsi.category == "soft_drinks"
    for t in file_terms:
        if t.brand == "Pepsi":
            assert t in pepsi.terms
    assert BrandTerm("Pepsi", "Pepsi Twist", "word") in pepsi.terms

    assert brands["Local Shop"].terms == (BrandTerm("Local Shop", "Local Shop", "word"),)

    other = create_org(conn, "Other Org")
    assert org_brands(conn, other.id, file_terms) == []


def _catalog_hits(text: str) -> list[str]:
    with (SEED_DIR / "brands.csv").open(encoding="utf-8", newline="") as f:
        categories = {row["brand"]: row["category"] for row in csv.DictReader(f)}
    terms = load_brand_terms()
    brands = [
        Brand(name, category, tuple(t for t in terms if t.brand == name))
        for name, category in categories.items()
    ]
    return sorted({hit.brand for hit in find_brand_hits(text, brands)})


def test_imported_sponsors_match() -> None:  # #93: brands of real sponsored posts
    assert _catalog_hits("codul HELI pe carVertical😘😘 #fy") == ["carVertical"]
    assert _catalog_hits("🤣🤣 @Spartan.Restaurant #fy #fyp") == ["Spartan"]
    assert _catalog_hits("La Happy găsești mereu ceva bun ❤️@happyrestaurants.ro #ad") == [
        "Happy Restaurants"
    ]
    assert _catalog_hits("Am vesti de la @banca_transilvania") == ["Banca Transilvania"]
    assert _catalog_hits("Anul acesta, ce bijuterii? @daar_labcreated_diamonds") == ["DAAR"]
    assert _catalog_hits("spray-uri Victoria’s Secret reduse") == ["Victoria's Secret"]


def test_brand_accounts_match_existing_brands() -> None:
    assert _catalog_hits("Eu daca eram in anii '90 😂 @pepsiromania") == ["Pepsi"]
    assert _catalog_hits("Black Friday la @emagromania e pe 6 noiembrie") == ["eMAG"]
    assert _catalog_hits("Am dat startul sărbătorilor alături de @tuborgsound") == ["Tuborg"]
    assert _catalog_hits("Co-authors: @brd_groupesocietegenerale") == ["BRD"]


def test_happy_alone_is_no_brand() -> None:
    assert _catalog_hits("Happy birthday, Happy new year!") == []
    assert _catalog_hits("Un drum spartan prin munți") == []
