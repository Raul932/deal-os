"""Holds (#136): a deal's status moves the Vault slots its Tier 2 lists."""

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.models.db import SCHEMA, create_tables
from app.models.schemas import (
    AcceptTier,
    ClientAnswerRequest,
    OfferPatch,
    OfferStatus,
    OfferTier,
    Organization,
)
from app.services import holds
from app.services.offers import (
    AnswerChangedError,
    answer_offer,
    get_offer,
    get_shared_offer,
    save_offer,
    update_offer,
)
from app.services.orgs import create_org
from app.services.slots import publish_production
from app.services.vault import list_vault, query_vault
from tests.test_offers import sample_offer
from tests.test_vault import TODAY, add_production, add_slot, asking

BASE = "http://test/"


def at(hour: int) -> datetime:
    return datetime(2026, 12, 12, hour, 0, tzinfo=UTC)


def deal(
    conn: sqlite3.Connection,
    org_id: int,
    slot_ids: Sequence[int],
    status: OfferStatus = "draft",
    *,
    brand: str = "Pepsi",
    owner_org_id: int | None = None,
    now: datetime | None = None,
) -> int:
    """Saves an offer of `org_id` whose Tier 2 lists the slots (read from `owner_org_id`'s
    Vault, the same organization unless given) and sets its status. A brand per deal keeps
    two deals from being runs of one brief."""
    vault = list_vault(conn, owner_org_id or org_id, media_base=BASE)
    listed = [s for s in vault if s.id in slot_ids]
    assert len(listed) == len(slot_ids)
    tier2 = OfferTier(creators=[], slots=listed, internal_assets=[], total_eur=0)
    offer = save_offer(
        conn, org_id, sample_offer().model_copy(update={"brand": brand, "tier2": tier2})
    )
    if status != "draft":
        set_status(conn, org_id, offer.id, status, now)
    return offer.id


def set_status(
    conn: sqlite3.Connection,
    org_id: int,
    offer_id: int,
    status: OfferStatus,
    now: datetime | None = None,
) -> None:
    assert update_offer(conn, org_id, offer_id, OfferPatch(status=status), now or at(10))


def status_of(conn: sqlite3.Connection, slot_id: int) -> str:
    row = conn.execute("SELECT status FROM placement_slots WHERE id = ?", (slot_id,)).fetchone()
    return str(row["status"])


def refs(conn: sqlite3.Connection, org_id: int, slot_id: int) -> dict[int, tuple[str, bool]]:
    """offer id → (hold, released) for the slot."""
    by_slot = holds.slot_deals(holds.org_deals(conn, org_id), holds.released_pairs(conn, org_id))
    return {r.offer_id: (r.hold, r.released) for r in by_slot.get(slot_id, [])}


def one_slot(conn: sqlite3.Connection, org_id: int, category: str = "soft_drinks") -> int:
    return add_slot(conn, add_production(conn, org_id, "Film A"), category)


def test_database_made_before_gets_slot_releases(tmp_path: Path) -> None:
    old = sqlite3.connect(tmp_path / "before_136.db")
    old.executescript(SCHEMA)
    old.execute("DROP TABLE slot_releases")
    old.commit()
    create_tables(old)
    tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "slot_releases" in tables
    old.close()


def test_sent_reserves_and_won_sells(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot])
    assert status_of(conn, slot) == "published"
    assert refs(conn, org.id, slot) == {offer: ("none", False)}
    set_status(conn, org.id, offer, "sent")
    assert status_of(conn, slot) == "reserved"
    set_status(conn, org.id, offer, "won")
    assert status_of(conn, slot) == "sold"
    set_status(conn, org.id, offer, "lost")
    assert status_of(conn, slot) == "published"
    set_status(conn, org.id, offer, "sent")
    set_status(conn, org.id, offer, "draft")
    assert status_of(conn, slot) == "published"


def test_two_sent_deals_both_hold(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], "sent", brand="Pepsi")
    second = deal(conn, org.id, [slot], "sent", brand="Fanta")
    assert refs(conn, org.id, slot) == {second: ("reserved", False), first: ("reserved", False)}
    assert list(refs(conn, org.id, slot)) == [second, first]  # newest offer first
    set_status(conn, org.id, first, "lost")
    assert status_of(conn, slot) == "reserved"
    set_status(conn, org.id, second, "lost")
    assert status_of(conn, slot) == "published"


def test_earlier_won_keeps_the_slot(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], "sent", brand="Pepsi")
    second = deal(conn, org.id, [slot], "sent", brand="Fanta")
    set_status(conn, org.id, first, "won", at(10))
    set_status(conn, org.id, second, "won", at(11))
    assert refs(conn, org.id, slot) == {second: ("none", False), first: ("sold", False)}
    assert status_of(conn, slot) == "sold"
    set_status(conn, org.id, first, "lost", at(12))
    assert refs(conn, org.id, slot) == {second: ("sold", False), first: ("none", False)}
    assert status_of(conn, slot) == "sold"


def test_a_won_deal_takes_the_slot_from_a_sent_one(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    waiting = deal(conn, org.id, [slot], "sent", brand="Pepsi")
    buyer = deal(conn, org.id, [slot], "won", brand="Fanta")
    assert refs(conn, org.id, slot) == {buyer: ("sold", False), waiting: ("none", False)}


def test_release_frees_only_that_deal(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], "sent", brand="Pepsi")
    second = deal(conn, org.id, [slot], "sent", brand="Fanta")
    draft = deal(conn, org.id, [slot], brand="Mirinda")
    assert holds.release(conn, org.id, slot, draft, at(11)) is False
    assert holds.release(conn, org.id, slot, first, at(11)) is True
    assert status_of(conn, slot) == "reserved"
    assert refs(conn, org.id, slot)[first] == ("none", True)
    assert refs(conn, org.id, slot)[second] == ("reserved", False)
    assert holds.release(conn, org.id, slot, first, at(11)) is False  # it holds nothing now
    assert holds.release(conn, org.id, slot, second, at(11)) is True
    assert status_of(conn, slot) == "published"
    # The deals keep their status.
    assert {d.offer_id: d.status for d in holds.org_deals(conn, org.id)} == {
        first: "sent",
        second: "sent",
        draft: "draft",
    }


def test_release_is_forgotten_when_the_deal_leaves_sent(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot], "sent")
    assert holds.release(conn, org.id, slot, offer, at(11))
    set_status(conn, org.id, offer, "draft")
    assert holds.released_pairs(conn, org.id) == set()
    set_status(conn, org.id, offer, "sent")
    assert status_of(conn, slot) == "reserved"
    assert refs(conn, org.id, slot) == {offer: ("reserved", False)}


def test_archiving_ends_the_hold(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot], "sent")
    assert update_offer(conn, org.id, offer, OfferPatch(archived=True), at(11))
    assert status_of(conn, slot) == "published"
    assert refs(conn, org.id, slot) == {}
    assert update_offer(conn, org.id, offer, OfferPatch(archived=False), at(12))
    assert status_of(conn, slot) == "reserved"


def test_a_listed_slot_that_left_the_vault_is_ignored(
    conn: sqlite3.Connection, org: Organization
) -> None:
    film = add_production(conn, org.id, "Film A")
    kept = add_slot(conn, film, "soft_drinks")
    deleted = add_slot(conn, film, "soft_drinks")
    taken_out = add_slot(conn, film, "soft_drinks")
    offer = deal(conn, org.id, [kept, deleted, taken_out])
    conn.execute("DELETE FROM placement_slots WHERE id = ?", (deleted,))
    conn.execute("UPDATE placement_slots SET status = 'approved' WHERE id = ?", (taken_out,))
    conn.commit()
    set_status(conn, org.id, offer, "sent")
    assert status_of(conn, kept) == "reserved"
    assert status_of(conn, taken_out) == "approved"
    set_status(conn, org.id, offer, "won")
    assert status_of(conn, kept) == "sold"
    assert status_of(conn, taken_out) == "approved"
    assert conn.execute("SELECT 1 FROM placement_slots WHERE id = ?", (deleted,)).fetchone() is None


def test_republished_slot_is_held_at_once(conn: sqlite3.Connection, org: Organization) -> None:
    film = add_production(conn, org.id, "Film A")
    slot = add_slot(conn, film, "soft_drinks")
    offer = deal(conn, org.id, [slot])
    conn.execute("UPDATE placement_slots SET status = 'approved' WHERE id = ?", (slot,))
    conn.commit()
    set_status(conn, org.id, offer, "sent")
    assert status_of(conn, slot) == "approved"
    assert publish_production(conn, org.id, film) == [slot]
    assert status_of(conn, slot) == "reserved"


def test_unreadable_tier2_is_skipped(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    broken = deal(conn, org.id, [slot], brand="Pepsi")
    good = deal(conn, org.id, [slot], brand="Fanta")
    conn.execute("UPDATE offers SET tier2_json = '{' WHERE id = ?", (broken,))
    conn.execute("UPDATE offers SET status = 'sent' WHERE id = ?", (broken,))
    conn.commit()
    by_id = {d.offer_id: d for d in holds.org_deals(conn, org.id)}
    assert by_id[broken].slot_ids == ()
    assert by_id[good].slot_ids == (slot,)
    set_status(conn, org.id, good, "sent")
    assert refs(conn, org.id, slot) == {good: ("reserved", False)}


def test_holds_are_scoped_to_the_organization(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    mine = one_slot(conn, org.id)
    theirs = one_slot(conn, other.id)
    deal(conn, other.id, [theirs], "sent")
    # An offer of the other organization that names this organization's slot changes nothing.
    stray = deal(conn, other.id, [mine], "sent", brand="Fanta", owner_org_id=org.id)
    assert status_of(conn, theirs) == "reserved"
    assert status_of(conn, mine) == "published"
    assert refs(conn, org.id, mine) == {}
    assert holds.release(conn, org.id, mine, stray, at(11)) is False
    assert holds.release(conn, org.id, theirs, stray, at(11)) is False


def test_reserved_slot_is_not_offered_to_a_new_brief(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot])

    def offered() -> list[int]:
        found = query_vault(conn, org.id, "soft_drinks", [], asking("Fanta"), TODAY, BASE)
        return [s.id for s in found]

    assert offered() == [slot]
    set_status(conn, org.id, offer, "sent")
    assert offered() == []
    set_status(conn, org.id, offer, "won")
    assert offered() == []
    set_status(conn, org.id, offer, "lost")
    assert offered() == [slot]


def test_asset_deals_list_live_deals_without_a_hold(
    conn: sqlite3.Connection, org: Organization
) -> None:
    offer = deal(conn, org.id, [], "sent")
    asset = (
        '{"id": "owned-event-nibiru", "kind": "owned_event", "name": "Nibiru", "description": "d",'
        ' "price_eur": 1000}'
    )
    tier2 = '{"creators": [], "slots": [], "internal_assets": [' + asset + '], "total_eur": 0}'
    conn.execute("UPDATE offers SET tier2_json = ? WHERE id = ?", (tier2, offer))
    conn.commit()
    by_key = holds.asset_deals(holds.org_deals(conn, org.id))
    assert [(r.offer_id, r.hold, r.released) for r in by_key["owned-event-nibiru"]] == [
        (offer, "none", False)
    ]
    assert update_offer(conn, org.id, offer, OfferPatch(archived=True), at(11))
    assert holds.asset_deals(holds.org_deals(conn, org.id)) == {}


def test_sync_all_backfills_deals_that_were_sent_or_won_before(
    conn: sqlite3.Connection, org: Organization
) -> None:
    sent_slot, won_slot, free_slot = (one_slot(conn, org.id) for _ in range(3))
    sent = deal(conn, org.id, [sent_slot], "sent", brand="Pepsi")
    won = deal(conn, org.id, [won_slot], "won", brand="Fanta")
    deal(conn, org.id, [free_slot], "draft", brand="Sprite")
    # The state before #136: the deals have their statuses, the slots were never synced.
    conn.execute("UPDATE placement_slots SET status = 'published'")
    conn.commit()
    holds.sync_all(conn)
    assert status_of(conn, sent_slot) == "reserved"
    assert status_of(conn, won_slot) == "sold"
    assert status_of(conn, free_slot) == "published"
    assert refs(conn, org.id, won_slot) == {won: ("sold", False)}
    assert refs(conn, org.id, sent_slot) == {sent: ("reserved", False)}
    holds.sync_all(conn)  # a second run changes nothing
    assert [status_of(conn, s) for s in (sent_slot, won_slot, free_slot)] == [
        "reserved",
        "sold",
        "published",
    ]


def test_restored_won_deal_does_not_take_the_slot_from_a_later_buyer(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], "won", brand="Pepsi", now=at(9))
    assert update_offer(conn, org.id, first, OfferPatch(archived=True), at(10))
    assert status_of(conn, slot) == "published"
    second = deal(conn, org.id, [slot], "won", brand="Fanta", now=at(11))
    assert status_of(conn, slot) == "sold"
    assert update_offer(conn, org.id, first, OfferPatch(archived=False), at(12))
    assert refs(conn, org.id, slot) == {second: ("sold", False), first: ("none", False)}
    assert status_of(conn, slot) == "sold"
    # Once the other deal is lost, the restored deal gets the slot back.
    set_status(conn, org.id, second, "lost", at(13))
    assert refs(conn, org.id, slot) == {second: ("none", False), first: ("sold", False)}


def test_restored_won_deal_regains_a_slot_nobody_else_holds(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot], "won", now=at(9))
    assert update_offer(conn, org.id, offer, OfferPatch(archived=True), at(10))
    assert update_offer(conn, org.id, offer, OfferPatch(archived=False), at(11))
    assert status_of(conn, slot) == "sold"


def test_a_guarded_restored_won_deal_is_not_shown_as_reserved(
    conn: sqlite3.Connection, org: Organization
) -> None:
    slot = one_slot(conn, org.id)
    first = deal(conn, org.id, [slot], "won", brand="Pepsi", now=at(9))
    assert update_offer(conn, org.id, first, OfferPatch(archived=True), at(10))
    sent = deal(conn, org.id, [slot], "sent", brand="Fanta", now=at(11))
    assert update_offer(conn, org.id, first, OfferPatch(archived=False), at(12))
    assert refs(conn, org.id, slot) == {sent: ("reserved", False), first: ("none", False)}


# --- The client's accept on the link (#131, Part A) -----------------------------------------


def _client_accepts(
    conn: sqlite3.Connection, org_id: int, offer_id: int, tier: AcceptTier, now: datetime
) -> None:
    offer = get_offer(conn, org_id, offer_id)
    assert offer is not None
    shared = get_shared_offer(conn, offer.share_token)
    assert shared is not None
    total = shared.tier2_total_eur if tier == "tier2" else shared.tier1_total_eur
    body = ClientAnswerRequest(
        kind="accepted", name="Maria Enache", tier=tier, shown_total_cents=round(total * 100)
    )
    assert answer_offer(conn, offer.share_token, body, now) is not None


def test_creators_only_accept_releases_the_slots(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """With "Creators only" the deal is Won but its Vault slot is released, not sold; set back to
    Sent, the deal holds the slot again."""
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot], "sent")
    assert status_of(conn, slot) == "reserved"
    _client_accepts(conn, org.id, offer, "tier1", at(11))
    won = get_offer(conn, org.id, offer)
    assert won is not None and won.status == "won"
    assert status_of(conn, slot) != "sold"
    assert status_of(conn, slot) == "published"
    assert refs(conn, org.id, slot) == {offer: ("none", True)}
    assert won.slot_states[slot] == "not_held"
    set_status(conn, org.id, offer, "sent", at(12))
    assert status_of(conn, slot) == "reserved"
    assert refs(conn, org.id, slot) == {offer: ("reserved", False)}


def test_declined_slots_stay_declined_after_archive_and_restore(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """I3: the Creators-only accept is saved with the deal, so an archive (which forgets the
    slot releases) and a restore do not make the Won deal buy the slots it declined."""
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot], "sent")
    _client_accepts(conn, org.id, offer, "tier1", at(11))
    assert update_offer(conn, org.id, offer, OfferPatch(archived=True), at(12))
    assert update_offer(conn, org.id, offer, OfferPatch(archived=False), at(13))
    restored = get_offer(conn, org.id, offer)
    assert restored is not None and restored.status == "won"
    assert status_of(conn, slot) == "published"
    assert refs(conn, org.id, slot) == {offer: ("none", True)}


def _token(conn: sqlite3.Connection, org_id: int, offer_id: int) -> str:
    offer = get_offer(conn, org_id, offer_id)
    assert offer is not None
    return offer.share_token


def test_tier2_accept_leaves_out_a_slot_bought_by_another_deal(
    conn: sqlite3.Connection, org: Organization
) -> None:
    """S2: another deal bought the slot after the client opened the link. The total the client
    saw included it, so the accept is refused; the reloaded view leaves the slot out."""
    slot = one_slot(conn, org.id)
    mine = deal(conn, org.id, [slot], "sent")
    token = _token(conn, org.id, mine)
    before = get_shared_offer(conn, token)
    assert before is not None and len(before.slots) == 1
    shown = round(before.tier2_total_eur * 100)
    deal(conn, org.id, [slot], "won", brand="Fanta", now=at(10))
    body = ClientAnswerRequest(kind="accepted", name="Maria", tier="tier2", shown_total_cents=shown)
    with pytest.raises(AnswerChangedError):
        answer_offer(conn, token, body, at(11))
    after = get_shared_offer(conn, token)
    assert after is not None and after.slots == [] and after.has_tier2 is False
    lone = get_offer(conn, org.id, mine)
    assert lone is not None and lone.status == "sent" and lone.answer is None


def test_tier2_accept_sells_the_slots(conn: sqlite3.Connection, org: Organization) -> None:
    slot = one_slot(conn, org.id)
    offer = deal(conn, org.id, [slot])
    _client_accepts(conn, org.id, offer, "tier2", at(11))
    assert status_of(conn, slot) == "sold"
    assert refs(conn, org.id, slot) == {offer: ("sold", False)}
    won = get_offer(conn, org.id, offer)
    assert won is not None and won.answer is not None and won.answer.tier == "tier2"
    assert won.slot_states[slot] == "sold_here"
