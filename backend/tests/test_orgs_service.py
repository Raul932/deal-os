import json
import sqlite3
from typing import Literal

import pytest

from app.models.schemas import (
    CreatorCreate,
    EntityCreate,
    ImportCounts,
    Organization,
    SponsorCreate,
)
from app.services.orgs import (
    EntityNotFoundError,
    InvalidOrgNameError,
    OrgExistsError,
    add_creator,
    add_entity,
    add_sponsor,
    brand_key,
    create_org,
    fold,
    get_org,
    get_org_by_slug,
    import_creators_csv,
    import_sponsors_csv,
    list_orgs,
    list_sponsors,
    normalize_handle,
    setup_status,
    slugify,
)

CREATOR_HEADER = (
    "name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,instagram_handle,notes\n"
)
SPONSOR_HEADER = (
    "brand,category,competitors,adjacent_categories,cooldown_days,budget_tier,"
    "age_restriction,is_ecosystem_partner,notes\n"
)


def count(conn: sqlite3.Connection, table: str, org_id: int) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE org_id = ?", (org_id,)).fetchone()[0]


def test_slugify() -> None:
    assert slugify("Global Records Group") == "global-records-group"
    assert slugify("  Țară & Co. ") == "tara-co"


def test_create_and_list_orgs(conn: sqlite3.Connection) -> None:
    a = create_org(conn, "First")
    b = create_org(conn, "Second")
    assert [o.id for o in list_orgs(conn)] == [a.id, b.id] and a.slug == "first"
    assert get_org(conn, a.id) == a and get_org(conn, 999) is None
    assert get_org_by_slug(conn, "second") == b and get_org_by_slug(conn, "nope") is None


def test_duplicate_org_name_raises(conn: sqlite3.Connection) -> None:
    create_org(conn, "Same")
    with pytest.raises(OrgExistsError):
        create_org(conn, "same")


def test_second_org_is_isolated(conn: sqlite3.Connection, org: Organization) -> None:  # AC 7
    other = create_org(conn, "Other Org")
    add_entity(conn, other.id, EntityCreate(name="Label B", kind="label"))
    add_sponsor(conn, other.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    add_creator(conn, other.id, CreatorCreate(name="Solo"))
    for table in ("entities", "sponsor_catalog", "creators"):
        assert count(conn, table, org.id) == 0
        assert count(conn, table, other.id) == 1


def test_add_is_an_upsert(conn: sqlite3.Connection, org: Organization) -> None:
    first, created = add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    again, created_again = add_sponsor(
        conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks", cooldown_days=90)
    )
    assert (created, created_again) == (True, False)
    assert again.id == first.id and again.cooldown_days == 90


def test_add_entity_twice_returns_the_existing_row(
    conn: sqlite3.Connection, org: Organization
) -> None:
    first, created = add_entity(conn, org.id, EntityCreate(name="Label", kind="label"))
    again, created_again = add_entity(conn, org.id, EntityCreate(name="Label", kind="agency"))
    assert (created, created_again) == (True, False) and again == first


def test_add_creator_upserts_and_starts_pending(
    conn: sqlite3.Connection, org: Organization
) -> None:
    first, created = add_creator(conn, org.id, CreatorCreate(name="C", youtube_handle="@c"))
    again, created_again = add_creator(conn, org.id, CreatorCreate(name="C", is_roster=False))
    assert (created, created_again) == (True, False) and again.id == first.id
    assert first.index_status == "pending" and first.handles.youtube_handle == "@c"
    assert (first.paid_exposures_count, first.active_cooldowns_count) == (0, 0)
    assert again.is_roster is False


def test_import_sponsors_parses_lists_and_flags(
    conn: sqlite3.Connection, org: Organization
) -> None:
    text = SPONSOR_HEADER + "Wolt,food_delivery,Glovo;Bolt Food,grocery_retail,60,high,,yes,n\n"
    assert import_sponsors_csv(conn, org.id, text) == ImportCounts(
        created=1, updated=0, skipped=0, errors=[]
    )
    row = conn.execute("SELECT * FROM sponsor_catalog").fetchone()
    assert json.loads(row["competitors_json"]) == ["Glovo", "Bolt Food"]
    assert row["is_ecosystem_partner"] == 1


def test_import_sponsors_blank_cooldown_is_sixty(
    conn: sqlite3.Connection, org: Organization
) -> None:
    import_sponsors_csv(conn, org.id, SPONSOR_HEADER + "X,coffee,,,,mid,,no,\n")
    assert conn.execute("SELECT cooldown_days FROM sponsor_catalog").fetchone()[0] == 60


def test_import_skips_unknown_category(conn: sqlite3.Connection, org: Organization) -> None:
    text = SPONSOR_HEADER + "IKEA,furniture,,,60,mid,,no,\n"
    assert import_sponsors_csv(conn, org.id, text) == ImportCounts(
        created=0, updated=0, skipped=1, errors=["row 1: unknown category furniture"]
    )
    assert count(conn, "sponsor_catalog", org.id) == 0


def test_import_creators_links_agency_and_roster_flag(
    conn: sqlite3.Connection, org: Organization
) -> None:
    text = CREATOR_HEADER + "A,Label X,true,,@a,,,\nB,,false,,,,,\n"
    assert import_creators_csv(conn, org.id, text).created == 2
    a, b = conn.execute("SELECT * FROM creators ORDER BY name").fetchall()
    assert a["is_roster"] == 1 and a["entity_id"] is not None and a["youtube_handle"] == "@a"
    assert b["is_roster"] == 0 and b["entity_id"] is None and b["index_status"] == "pending"
    kind = conn.execute("SELECT kind FROM entities WHERE id = ?", (a["entity_id"],)).fetchone()[0]
    assert kind == "agency"


def test_import_twice_counts_updates(conn: sqlite3.Connection, org: Organization) -> None:
    text = CREATOR_HEADER + "A,,true,,,,,\n"
    import_creators_csv(conn, org.id, text)
    assert import_creators_csv(conn, org.id, text) == ImportCounts(
        created=0, updated=1, skipped=0, errors=[]
    )


def test_reimport_after_rename_matches_by_handle(
    conn: sqlite3.Connection, org: Organization
) -> None:  # S1
    text = CREATOR_HEADER + "Alice,,true,,@alice_yt,Alice_TT,,\n"
    import_creators_csv(conn, org.id, text)
    conn.execute("UPDATE creators SET name = 'Alice M' WHERE org_id = ?", (org.id,))
    conn.commit()
    counts = import_creators_csv(conn, org.id, text.replace("@alice_yt", "ALICE_YT"))
    assert counts == ImportCounts(created=0, updated=1, skipped=0, errors=[])
    assert [r[0] for r in conn.execute("SELECT name FROM creators")] == ["Alice M"]


def test_force_watchlist(conn: sqlite3.Connection, org: Organization) -> None:
    import_creators_csv(conn, org.id, CREATOR_HEADER + "A,,true,,,,,\n", force_watchlist=True)
    assert conn.execute("SELECT is_roster FROM creators").fetchone()[0] == 0


def test_import_reads_a_csv_with_a_bom(conn: sqlite3.Connection, org: Organization) -> None:
    text = "﻿" + CREATOR_HEADER + "A,,true,,,,,\n"  # Review Focus 1
    assert import_creators_csv(conn, org.id, text).created == 1


@pytest.mark.parametrize("name", ["Carla's Dreams", "Vlad Neamțu", "Ted's Coffee"])
def test_names_round_trip(conn: sqlite3.Connection, org: Organization, name: str) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name=name))  # Review Focus 2
    assert creator.name == name
    stored = conn.execute("SELECT name FROM creators WHERE id = ?", (creator.id,)).fetchone()[0]
    assert stored == name


def test_import_skips_rows_without_a_name_and_reports_them(
    conn: sqlite3.Connection, org: Organization
) -> None:
    text = CREATOR_HEADER + "A,,true,,,,,\n\n,,true,,,,,\n"
    assert import_creators_csv(conn, org.id, text) == ImportCounts(
        created=1, updated=0, skipped=1, errors=["row 2: missing name"]
    )


def test_import_missing_column_raises(conn: sqlite3.Connection, org: Organization) -> None:
    with pytest.raises(ValueError, match="missing column: brand"):
        import_sponsors_csv(conn, org.id, "category\nx\n")


def test_watchlist_import_keeps_roster_and_blank_cells_keep_values(
    conn: sqlite3.Connection,
) -> None:  # I1
    org = create_org(conn, "Keep Org")
    import_creators_csv(conn, org.id, CREATOR_HEADER + "INNA,Agency X,true,UC1,@inna,,,note\n")
    import_creators_csv(conn, org.id, CREATOR_HEADER + "INNA,,,,,,,\n", force_watchlist=True)
    row = conn.execute("SELECT * FROM creators WHERE name = 'INNA'").fetchone()
    assert row["is_roster"] == 1
    assert row["entity_id"] is not None
    assert (row["youtube_channel_id"], row["youtube_handle"], row["notes"]) == (
        "UC1",
        "@inna",
        "note",
    )


def test_sponsor_reimport_keeps_name_variants(conn: sqlite3.Connection) -> None:  # I2
    org = create_org(conn, "Sponsor Org")
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(brand="Orange", category="telecom", name_variants=["Orange RO"], notes="n"),
    )
    import_sponsors_csv(conn, org.id, SPONSOR_HEADER + "Orange,telecom,,,60,mid,,false,\n")
    row = conn.execute("SELECT * FROM sponsor_catalog WHERE brand = 'Orange'").fetchone()
    assert json.loads(row["name_variants_json"]) == ["Orange RO"]
    assert row["notes"] == "n"


def test_creator_cannot_use_another_orgs_entity(conn: sqlite3.Connection) -> None:  # I3
    a = create_org(conn, "Org A")
    b = create_org(conn, "Org B")
    entity, _ = add_entity(conn, b.id, EntityCreate(name="Other Agency", kind="agency"))
    with pytest.raises(EntityNotFoundError):
        add_creator(conn, a.id, CreatorCreate(name="X", entity_id=entity.id))


def test_missing_or_blank_is_roster_means_roster(conn: sqlite3.Connection) -> None:  # S1
    org = create_org(conn, "Roster Org")
    import_creators_csv(conn, org.id, "name,agency\nA,\n")
    import_creators_csv(conn, org.id, CREATOR_HEADER + "B,,,,,,,\nC,,no,,,,,\n")
    rows = {r["name"]: r["is_roster"] for r in conn.execute("SELECT name, is_roster FROM creators")}
    assert rows == {"A": 1, "B": 1, "C": 0}


def test_name_without_ascii_has_no_slug(conn: sqlite3.Connection) -> None:  # S3
    with pytest.raises(InvalidOrgNameError):
        create_org(conn, "Глобал")


def test_insert_race_is_org_exists(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:  # S4
    create_org(conn, "Race")
    monkeypatch.setattr("app.services.orgs.get_org_by_slug", lambda *_args: None)  # pyright: ignore
    with pytest.raises(OrgExistsError):
        create_org(conn, "Race")


@pytest.mark.parametrize(
    ("value", "site", "expected"),
    [
        ("ana", "youtube", "@ana"),
        ("@ana", "youtube", "@ana"),
        ("  @ana  ", "tiktok", "@ana"),
        ("https://www.youtube.com/@ana", "youtube", "@ana"),
        ("youtube.com/@ana/videos", "youtube", "@ana"),
        ("https://www.tiktok.com/@ana?lang=ro", "tiktok", "@ana"),
        ("https://m.tiktok.com/@ana/video/1", "tiktok", "@ana"),
        ("", "youtube", None),
        ("  ", "tiktok", None),
        ("@", "tiktok", None),
        (None, "youtube", None),
    ],
)
def test_normalize_handle(
    value: str | None, site: Literal["youtube", "tiktok"], expected: str | None
) -> None:
    assert normalize_handle(value, site) == expected


def test_fold_is_not_cached_but_brand_names_are() -> None:
    # `fold` also folds whole scripts and transcripts: caching it would keep them in memory.
    assert not hasattr(fold, "cache_info")
    assert hasattr(brand_key, "cache_info")
    assert fold("  Ñandú ") == "nandu"
    assert brand_key("Coca-Cola") == brand_key("coca cola")


# --- #182: roster sponsors ----------------------------------------------------------------


def paid(conn: sqlite3.Connection, creator_id: int, brand: str, kind: str = "paid_ad") -> None:
    """One ledger row for `brand`, written directly."""
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, brand, category, exposure_type, posted_at)"
        " VALUES (?, ?, 'soft_drinks', ?, '2026-12-01')",
        (creator_id, brand, kind),
    )
    conn.commit()


def market(conn: sqlite3.Connection, org: Organization, brand: str = "Pepsi") -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand=brand, category="soft_drinks"))


def roster_brands(conn: sqlite3.Connection, org: Organization) -> list[str]:
    return [s.brand for s in list_sponsors(conn, org.id, roster_only=True)]


def test_market_brand_is_not_listed_until_a_roster_paid_post(
    conn: sqlite3.Connection, org: Organization
) -> None:
    market(conn, org)
    assert roster_brands(conn, org) == []
    roster, _ = add_creator(conn, org.id, CreatorCreate(name="Selly"))
    paid(conn, roster.id, "Pepsi")
    [s] = list_sponsors(conn, org.id, roster_only=True)
    assert (s.brand, s.is_roster_sponsor, s.roster_paid_posts) == ("Pepsi", True, 1)


def test_hand_added_sponsor_is_listed_with_no_exposure(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="FOREO", category="beauty"), by_user=True)
    [s] = list_sponsors(conn, org.id, roster_only=True)
    assert (s.brand, s.is_roster_sponsor, s.roster_paid_posts) == ("FOREO", True, 0)


def test_watchlist_paid_post_does_not_promote(conn: sqlite3.Connection, org: Organization) -> None:
    market(conn, org)
    watched, _ = add_creator(conn, org.id, CreatorCreate(name="Other", is_roster=False))
    paid(conn, watched.id, "Pepsi")
    assert roster_brands(conn, org) == []


def test_other_org_roster_post_does_not_promote(
    conn: sqlite3.Connection, org: Organization
) -> None:
    market(conn, org)
    other = create_org(conn, "Other Agency")
    theirs, _ = add_creator(conn, other.id, CreatorCreate(name="Theirs"))
    paid(conn, theirs.id, "Pepsi")
    assert roster_brands(conn, org) == []


def test_only_paid_ad_counts(conn: sqlite3.Connection, org: Organization) -> None:
    market(conn, org)
    roster, _ = add_creator(conn, org.id, CreatorCreate(name="Selly"))
    paid(conn, roster.id, "Pepsi", "safety_risk")
    paid(conn, roster.id, "Pepsi", "organic_visual")
    assert roster_brands(conn, org) == []


def test_seed_rerun_keeps_the_hand_mark(conn: sqlite3.Connection, org: Organization) -> None:
    data = SponsorCreate(brand="Pepsi", category="soft_drinks")
    add_sponsor(conn, org.id, data, by_user=True)
    add_sponsor(conn, org.id, data)
    assert roster_brands(conn, org) == ["Pepsi"]


def test_hand_add_promotes_a_market_brand(conn: sqlite3.Connection, org: Organization) -> None:
    market(conn, org)
    sponsor, created = add_sponsor(
        conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"), by_user=True
    )
    assert (created, sponsor.is_roster_sponsor) == (False, True)


def test_csv_import_by_user_marks_rows(conn: sqlite3.Connection, org: Organization) -> None:
    import_sponsors_csv(conn, org.id, "brand,category\nFOREO,beauty\n", by_user=True)
    import_sponsors_csv(conn, org.id, "brand,category\nPepsi,soft_drinks\n")
    assert roster_brands(conn, org) == ["FOREO"]


def test_list_sponsors_default_returns_every_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:
    market(conn, org)
    add_sponsor(conn, org.id, SponsorCreate(brand="FOREO", category="beauty"), by_user=True)
    marks = {s.brand: s.is_roster_sponsor for s in list_sponsors(conn, org.id)}
    assert marks == {"FOREO": True, "Pepsi": False}


def test_setup_status_counts_roster_sponsors(conn: sqlite3.Connection, org: Organization) -> None:
    market(conn, org)
    add_sponsor(conn, org.id, SponsorCreate(brand="FOREO", category="beauty"), by_user=True)
    assert setup_status(conn, org.id).sponsors_count == 1
