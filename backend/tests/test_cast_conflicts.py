import sqlite3
from datetime import timedelta

from app.graphs.production import CastConflicts, cast_conflict_check
from app.models.schemas import (
    CastMemberInput,
    CastSuggestion,
    CharacterSlots,
    CreatorCreate,
    Organization,
    ProductionUpdate,
    SponsorCreate,
)
from app.services.orgs import add_creator, add_sponsor, create_org
from app.services.productions import (
    cast_suggestions,
    create_production,
    production_row,
    update_production,
)
from app.services.slots import get_analysis, slot_characters
from tests.production_fixtures import (
    MEDIA_BASE,
    TODAY,
    add_exposure,
    add_paid_exposure,
    make_creator,
    seed_food_and_drinks,
)


def days_ago(days: int) -> str:
    return f"{TODAY - timedelta(days=days)}T10:00:00"


def blocked_names(result: CastConflicts, category: str) -> set[str]:
    return {b.brand for b in result.blocked.get(category, [])}


def test_conflict_blocks_rivals_with_evidence(conn: sqlite3.Connection, org: Organization) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo Zeciu")
    wolt = add_paid_exposure(conn, theo, "Wolt", "food_delivery", "2026-12-09T18:00:00")

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert blocked_names(result, "food_delivery") == {"Glovo", "Bolt Food", "Uber Eats"}
    for blocked in result.blocked["food_delivery"]:
        assert blocked.exposure is not None and blocked.exposure.id == wolt
        assert "3 days ago" in blocked.reason and "60-day" in blocked.reason
        assert "Theo Zeciu" in blocked.reason
    assert result.incumbents == {"food_delivery": ["Wolt"]}
    assert "wolt" in result.affinity
    assert result.affinity["wolt"].brand == "Wolt"


def test_conflict_reads_cast_in_one_query(conn: sqlite3.Connection, org: Organization) -> None:
    seed_food_and_drinks(conn, org.id)
    cast = [make_creator(conn, org.id, name) for name in ("Theo", "Selly", "Anda")]
    for creator, brand in zip(cast, ("Wolt", "Coca-Cola", "Lidl"), strict=True):
        add_paid_exposure(conn, creator, brand, "food_delivery", days_ago(5))
    statements: list[str] = []
    conn.set_trace_callback(statements.append)

    cast_conflict_check(conn, org.id, cast, TODAY, MEDIA_BASE)

    conn.set_trace_callback(None)
    assert len([s for s in statements if "brand_exposures" in s]) == 1


def test_conflict_with_no_cast_runs_no_query(conn: sqlite3.Connection, org: Organization) -> None:
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    result = cast_conflict_check(conn, org.id, [], TODAY, MEDIA_BASE, sponsors=[])
    conn.set_trace_callback(None)
    assert statements == []
    assert result.blocked == {} and result.affinity == {} and result.incumbents == {}


def test_conflict_outside_cooldown_is_affinity_only(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_food_and_drinks(conn, org.id)
    for days, blocked, affinity in ((61, False, True), (60, True, True), (181, False, False)):
        creator = make_creator(conn, org.id, f"Creator {days}")
        add_paid_exposure(conn, creator, "Wolt", "food_delivery", days_ago(days))
        result = cast_conflict_check(conn, org.id, [creator], TODAY, MEDIA_BASE)
        assert ("food_delivery" in result.blocked) is blocked, days
        assert ("wolt" in result.affinity) is affinity, days


def test_conflict_ignores_organic_and_other_orgs(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo")
    add_exposure(conn, theo, "Wolt", "food_delivery", days_ago(3), exposure_type="organic_visual")
    other = create_org(conn, "Other Org")
    stranger = make_creator(conn, other.id, "Stranger")
    add_paid_exposure(conn, stranger, "Wolt", "food_delivery", days_ago(3))

    result = cast_conflict_check(conn, org.id, [theo, stranger], TODAY, MEDIA_BASE)

    assert result.blocked == {} and result.affinity == {}


def test_conflict_brand_outside_catalog_blocks_nothing(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo")
    add_paid_exposure(conn, theo, "Foodpanda", "food_delivery", days_ago(3))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert result.blocked == {}
    assert result.affinity["foodpanda"].brand == "Foodpanda"


def test_conflict_two_incumbents_block_each_other(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo")
    selly = make_creator(conn, org.id, "Selly")
    wolt = add_paid_exposure(conn, theo, "Wolt", "food_delivery", days_ago(3))
    glovo = add_paid_exposure(conn, selly, "Glovo", "food_delivery", days_ago(10))

    result = cast_conflict_check(conn, org.id, [theo, selly], TODAY, MEDIA_BASE)

    blocked = {b.brand: b for b in result.blocked["food_delivery"]}
    assert set(blocked) == {"Wolt", "Glovo", "Bolt Food", "Uber Eats"}
    wolt_evidence = blocked["Wolt"].exposure
    glovo_evidence = blocked["Glovo"].exposure
    assert wolt_evidence is not None and wolt_evidence.id == glovo
    assert glovo_evidence is not None and glovo_evidence.id == wolt
    assert sorted(result.incumbents["food_delivery"]) == ["Glovo", "Wolt"]


def test_conflict_matches_name_variant(conn: sqlite3.Connection, org: Organization) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo")
    add_paid_exposure(conn, theo, "WOLT ROMÂNIA", "food_delivery", days_ago(3))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert blocked_names(result, "food_delivery") == {"Glovo", "Bolt Food", "Uber Eats"}
    assert result.incumbents == {"food_delivery": ["Wolt"]}
    assert result.affinity["wolt"].brand == "Wolt"


def test_conflict_reverse_competitor_listing(conn: sqlite3.Connection, org: Organization) -> None:
    seed_food_and_drinks(conn, org.id)
    add_sponsor(
        conn, org.id, SponsorCreate(brand="Tazz", category="food_delivery", competitors=["Wolt"])
    )
    theo = make_creator(conn, org.id, "Theo")
    add_paid_exposure(conn, theo, "Wolt", "food_delivery", days_ago(3))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert "Tazz" in blocked_names(result, "food_delivery")


def test_conflict_newest_post_is_the_evidence(conn: sqlite3.Connection, org: Organization) -> None:
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo")
    add_paid_exposure(conn, theo, "Wolt", "food_delivery", days_ago(20))
    newest = add_paid_exposure(conn, theo, "Wolt", "food_delivery", days_ago(2))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert len(result.blocked["food_delivery"]) == 3
    for blocked in result.blocked["food_delivery"]:
        assert blocked.exposure is not None and blocked.exposure.id == newest
    assert result.affinity["wolt"].exposure.id == newest


def test_paid_post_brand_is_matched_like_the_catalog_does(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I3: "Coca Cola" is Coca-Cola, "Wolt Market" opens with Wolt: both block their rivals."""
    seed_food_and_drinks(conn, org.id)
    theo = make_creator(conn, org.id, "Theo Zeciu")
    add_paid_exposure(conn, theo, "Coca Cola", "soft_drinks", days_ago(5))
    add_paid_exposure(conn, theo, "Wolt Market", "food_delivery", days_ago(5))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert blocked_names(result, "soft_drinks") == {"Pepsi"}
    assert blocked_names(result, "food_delivery") == {"Glovo", "Bolt Food", "Uber Eats"}
    assert result.incumbents == {"soft_drinks": ["Coca-Cola"], "food_delivery": ["Wolt"]}
    assert "coca-cola" in result.affinity


def test_block_lasts_for_the_stricter_cooldown(conn: sqlite3.Connection, org: Organization) -> None:
    """S2: Wolt 60 days, Glovo 90: a 75-day-old Wolt post still blocks Glovo, not Bolt Food."""
    seed_food_and_drinks(conn, org.id)
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Glovo",
            category="food_delivery",
            competitors=["Bolt Food", "Wolt", "Uber Eats"],
            budget_tier="high",
            cooldown_days=90,
        ),
    )
    theo = make_creator(conn, org.id, "Theo Zeciu")
    add_paid_exposure(conn, theo, "Wolt", "food_delivery", days_ago(75))

    result = cast_conflict_check(conn, org.id, [theo], TODAY, MEDIA_BASE)

    assert blocked_names(result, "food_delivery") == {"Glovo"}
    [glovo] = result.blocked["food_delivery"]
    assert "90-day cooldown" in glovo.reason
    assert result.incumbents == {"food_delivery": ["Wolt"]}


# --- Cast suggestions and characters (#116) ----------------------------------------------


def script(conn: sqlite3.Connection, org_id: int, text: str) -> int:
    return create_production(
        conn,
        org_id,
        title="Script",
        type="film",
        budget_eur=None,
        entity_id=None,
        cast=[],
        raw_text=text,
    )


def suggestions(
    conn: sqlite3.Connection, org_id: int, production_id: int, characters: list[str] | None = None
) -> list[CastSuggestion]:
    row = production_row(conn, org_id, production_id)
    assert row is not None
    return cast_suggestions(conn, org_id, row, characters or [])


def character_slot(
    conn: sqlite3.Connection, production_id: int, character: str | None, *, internal: bool = False
) -> None:
    conn.execute(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " character, value_eur, status, is_internal)"
        " VALUES (?, 1, 'INT. ROOM - DAY', 'food_delivery', ?, 1000, 'draft', ?)",
        (production_id, character, int(internal)),
    )
    conn.commit()


def test_a_roster_creator_named_in_the_script_is_suggested_not_cast(
    conn: sqlite3.Connection, org: Organization
) -> None:
    selly = make_creator(conn, org.id, "Selly")
    make_creator(conn, org.id, "Theo Zeciu")
    pid = script(conn, org.id, "INT. CAMERA - ZI\nSelly intră în cameră și râde.")
    analysis = get_analysis(conn, org.id, pid, MEDIA_BASE)
    assert analysis is not None
    assert analysis.cast_suggestions == [CastSuggestion(creator_id=selly, name="Selly")]
    assert analysis.production.cast == []


def test_a_name_inside_another_word_is_not_a_match(
    conn: sqlite3.Connection, org: Organization
) -> None:
    make_creator(conn, org.id, "Ana")
    pid = script(conn, org.id, "TUDOR\nAm mâncat o banana la micul dejun.")
    assert suggestions(conn, org.id, pid) == []


def test_a_name_that_is_a_character_carries_the_character(
    conn: sqlite3.Connection, org: Organization
) -> None:
    antonia = make_creator(conn, org.id, "Antónia")
    pid = script(conn, org.id, "ANTONIA\nBună dimineața!")
    assert suggestions(conn, org.id, pid, ["ANTONIA", "TUDOR"]) == [
        CastSuggestion(creator_id=antonia, name="Antónia", character="ANTONIA")
    ]


def test_cast_members_and_dismissed_creators_are_not_suggested(
    conn: sqlite3.Connection, org: Organization
) -> None:
    selly = make_creator(conn, org.id, "Selly")
    theo = make_creator(conn, org.id, "Theo Zeciu")
    andrei = make_creator(conn, org.id, "Andrei")
    pid = script(conn, org.id, "Selly, Theo Zeciu și Andrei pleacă la mare.")
    update_production(
        conn,
        org.id,
        pid,
        ProductionUpdate(cast=[CastMemberInput(creator_id=selly)], dismissed_cast=[theo]),
    )
    assert [s.creator_id for s in suggestions(conn, org.id, pid)] == [andrei]


def test_a_non_roster_creator_is_never_suggested(
    conn: sqlite3.Connection, org: Organization
) -> None:
    add_creator(conn, org.id, CreatorCreate(name="Selly", is_roster=False))
    other = create_org(conn, "Other Org")
    make_creator(conn, other.id, "Theo Zeciu")
    pid = script(conn, org.id, "Selly și Theo Zeciu pleacă la mare.")
    assert suggestions(conn, org.id, pid) == []


def test_characters_are_counted_from_sponsor_slots(
    conn: sqlite3.Connection, org: Organization
) -> None:
    pid = script(conn, org.id, "INT. ROOM - DAY\nHello.")
    for _ in range(4):
        character_slot(conn, pid, "ANDA")
    character_slot(conn, pid, "TUDOR")
    character_slot(conn, pid, None)
    character_slot(conn, pid, "TUDOR", internal=True)
    character_slot(conn, pid, "TUDOR", internal=True)
    analysis = get_analysis(conn, org.id, pid, MEDIA_BASE)
    assert analysis is not None
    assert analysis.characters == [
        CharacterSlots(name="ANDA", slots=4),
        CharacterSlots(name="TUDOR", slots=1),
    ]
    assert slot_characters([]) == []
