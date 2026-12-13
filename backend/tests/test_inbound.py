import json
import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timedelta

import pytest

from app.graphs.inbound import (
    Candidate,
    CreatorAudit,
    PricedCandidate,
    Tier1Pick,
    asking_brand,
    audit_exposures,
    expand_competitors,
    force_blocks,
    match_creators,
    parse_brief,
    select_tier1,
    select_tier2,
)
from app.models.schemas import (
    Audience,
    CompetitorExpansion,
    CreatorCreate,
    ExposureType,
    Finding,
    InternalAsset,
    Organization,
    ParsedBrief,
    ScoreParts,
    Severity,
    Slot,
    SponsorCreate,
)
from app.services import contact_sheet
from app.services.audience import store_estimate
from app.services.cache import JsonValue
from app.services.creators import active_cooldowns
from app.services.detection import Brand, BrandTerm
from app.services.ledger import detect_visual_creator
from app.services.offers import brief_key, get_offer, save_offer
from app.services.orgs import add_creator, add_sponsor, create_org, suggest_sponsor
from app.services.severity import AskingBrand
from tests.test_ledger import COKE_TILE_4, FakeTools
from tests.test_offers import sample_offer
from tests.test_sponsors_api import BRAUN, ScriptedClient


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


class Unreachable:
    """A client for runs that must not call the LLM."""

    @property
    def model_id(self) -> str:
        return "unreachable"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise AssertionError("unreachable: this run must not call the LLM")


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


def test_expand_missing_brand_is_none(conn: sqlite3.Connection, org: Organization) -> None:
    assert expand_competitors(conn, org.id, None, client=Unreachable()) is None


def test_expand_known_brand_makes_no_llm_call(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    found = expand_competitors(conn, org.id, "Pepsi", client=Unreachable())
    assert found is not None and found.category == "soft_drinks"


def test_expand_unknown_brand_uses_the_suggestion(
    conn: sqlite3.Connection, org: Organization
) -> None:  # #51 AC 4
    _pepsi(conn, org)
    found = expand_competitors(conn, org.id, "Braun", client=ScriptedClient(BRAUN))
    assert found is not None
    assert found.competitors == ["Philips", "Remington"]
    assert found == suggest_sponsor("Braun", client=ScriptedClient(BRAUN))


def test_expand_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)
    other = create_org(conn, "Other Org")
    with pytest.raises(AssertionError, match="unreachable"):
        expand_competitors(conn, other.id, "Pepsi", client=Unreachable())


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
    with pytest.raises(AssertionError, match="unreachable"):
        expand_competitors(conn, org.id, "Pepsiko", client=Unreachable())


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


def make_premium(
    conn: sqlite3.Connection, creator_id: int, fee: float, refused: Sequence[str] = ()
) -> None:
    """Makes the creator premium at `fee`, refusing the `refused` categories."""
    conn.execute(
        "UPDATE creators SET is_premium = 1, base_fee_eur = ?, refused_categories_json = ?"
        " WHERE id = ?",
        (fee, json.dumps(list(refused)), creator_id),
    )
    conn.commit()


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


def test_asking_brand_from_expansion_override_and_unknown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    brief = ParsedBrief.model_validate(_brief())
    expansion = CompetitorExpansion(
        category="soft_drinks",
        competitors=["Coca-Cola", "Fanta"],
        adjacent_categories=[],
        cooldown_days=45,
        name_variants=["Pepsi Max"],
    )
    asking = asking_brand(conn, org.id, brief, expansion)
    assert asking == AskingBrand("Pepsi", ("Pepsi Max",), ("Coca-Cola", "Fanta"), 45, ("alcohol",))
    assert asking_brand(conn, org.id, brief, expansion, ["Wolt"]).competitors == ("Wolt",)
    unknown = asking_brand(conn, org.id, brief, None)
    assert unknown.competitors == ()
    assert unknown.name_variants == ()
    assert unknown.cooldown_days == 60
    with pytest.raises(ValueError, match="the brief needs a brand"):
        asking_brand(conn, org.id, ParsedBrief.model_validate(_brief(brand=None)), expansion)


def _coke(conn: sqlite3.Connection, org: Organization, cooldown: int = 90) -> None:
    add_sponsor(
        conn,
        org.id,
        SponsorCreate(
            brand="Coca-Cola",
            category="soft_drinks",
            competitors=["Pepsi"],
            cooldown_days=cooldown,
            name_variants=["Coke", "Coca Cola"],
        ),
    )


def test_asking_brand_resolves_the_canonical_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    brief = ParsedBrief.model_validate(_brief(brand="Pepsi Max Zero"))
    asking = asking_brand(conn, org.id, brief, expand_competitors(conn, org.id, brief.brand))
    assert asking.brand == "Pepsi"
    assert "Pepsi Max" in asking.name_variants
    selly = _creator(conn, org.id, "Selly")
    add_exposure(conn, selly, "Pepsi", "soft_drinks", "paid_ad", _days_ago(4))
    audits = audit_exposures(conn, org.id, [selly], asking, TODAY, "")
    assert audits[selly].severity == "prior_partner"


def test_competitor_variant_spelling_still_hard_blocks(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _pepsi(conn, org)
    _coke(conn, org)
    selly = _creator(conn, org.id, "Selly")
    add_exposure(conn, selly, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(4))
    brief = ParsedBrief.model_validate(_brief())
    asking = asking_brand(conn, org.id, brief, expand_competitors(conn, org.id, "Pepsi"), ["Coke"])
    assert audit_exposures(conn, org.id, [selly], asking, TODAY, "")[selly].severity == "hard_block"


def test_audit_uses_the_stricter_cooldown(conn: sqlite3.Connection, org: Organization) -> None:
    _pepsi(conn, org)  # Pepsi cooldown 60
    _coke(conn, org, 90)
    selly = _creator(conn, org.id, "Selly")
    add_exposure(conn, selly, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(70))
    brief = ParsedBrief.model_validate(_brief())
    asking = asking_brand(conn, org.id, brief, expand_competitors(conn, org.id, "Pepsi"))
    assert asking.cooldown_days == 60
    # The profile shows Coca-Cola's 90-day cooldown as active at 70 days: the audit agrees.
    assert active_cooldowns(conn, org.id, selly, TODAY)
    assert audit_exposures(conn, org.id, [selly], asking, TODAY, "")[selly].severity == "hard_block"
    add_exposure(conn, selly, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(91))
    other = _creator(conn, org.id, "Other")
    add_exposure(conn, other, "Coca-Cola", "soft_drinks", "paid_ad", _days_ago(91))
    assert audit_exposures(conn, org.id, [other], asking, TODAY, "")[other].severity == "clean"


# --- match_creators ----------------------------------------------------------------------


def _indexed(
    conn: sqlite3.Connection,
    org_id: int,
    name: str,
    er: float,
    posts: int,
    views: int = 50_000,
) -> int:
    """An indexed creator with `posts` posts spread evenly over the 7 days before TODAY."""
    cid = _creator(conn, org_id, name)
    conn.execute(
        "UPDATE creators SET median_views_10 = ?, comments_to_views = ? WHERE id = ?",
        (views, er, cid),
    )
    for i in range(posts):
        add_post(conn, cid, _days_ago(1) - timedelta(days=7 * i / (posts - 1)))
    conn.commit()
    return cid


def test_match_scores_engagement_and_activity(conn: sqlite3.Connection, org: Organization) -> None:
    _indexed(conn, org.id, "Bravo", 0.002, 3)  # 3 posts in the 28-day window
    _indexed(conn, org.id, "Alpha", 0.001, 5)  # 5 posts
    _indexed(conn, org.id, "Charlie", 0.002, 5)
    result = match_creators(conn, org.id, [], TODAY)
    # No audience data: fit counts as 0.5, so score = (0.30 × 0.5 + 0.15 × momentum) / 0.45.
    # Charlie 1.0 → 0.30 / 0.45 = 0.6667; Bravo 0.8 → 0.27 / 0.45 = 0.6;
    # Alpha 0.75 → 0.2625 / 0.45 = 0.5833.
    assert [(c.name, c.match_score) for c in result.candidates] == [
        ("Charlie", 0.6667),
        ("Bravo", 0.6),
        ("Alpha", 0.5833),
    ]
    assert [c.score_parts for c in result.candidates] == [
        ScoreParts(audience_fit=None, engagement_momentum=m) for m in (1.0, 0.8, 0.75)
    ]


def test_match_is_deterministic(conn: sqlite3.Connection, org: Organization) -> None:
    for name in ("B", "A", "C"):
        _indexed(conn, org.id, name, 0.001, 3)
    first = match_creators(conn, org.id, [], TODAY)
    assert first.candidates == match_creators(conn, org.id, [], TODAY).candidates
    assert [c.name for c in first.candidates] == ["A", "B", "C"]


def test_match_skips_unindexed_creators(conn: sqlite3.Connection, org: Organization) -> None:
    _indexed(conn, org.id, "Indexed", 0.001, 3)
    _creator(conn, org.id, "Fresh")
    result = match_creators(conn, org.id, [], TODAY)
    assert [c.name for c in result.candidates] == ["Indexed"]
    assert result.not_indexed == ["Fresh"]


def test_match_missing_metrics_count_as_zero(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _indexed(conn, org.id, "Bare", 0.0, 0)
    conn.execute("UPDATE creators SET comments_to_views = NULL WHERE id = ?", (cid,))
    conn.commit()
    # momentum 0, fit unknown: 0.30 × 0.5 / 0.45 = 0.3333
    assert match_creators(conn, org.id, [], TODAY).candidates[0].match_score == 0.3333


def test_exclusion_hit_is_not_a_candidate(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _indexed(conn, org.id, "Drinker", 0.001, 3)
    exposure_id = add_exposure(conn, cid, "Ursus", "Beer", "paid_ad", _days_ago(10))
    result = match_creators(conn, org.id, ["alcohol"], TODAY)
    assert result.candidates == []
    assert [(e.creator_id, e.exclusion, e.exposure_id) for e in result.excluded] == [
        (cid, "alcohol", exposure_id)
    ]
    assert [c.name for c in match_creators(conn, org.id, [], TODAY).candidates] == ["Drinker"]


def test_low_confidence_safety_risk_stays_a_candidate(
    conn: sqlite3.Connection, org: Organization
) -> None:
    soft = _indexed(conn, org.id, "Soft", 0.001, 3)
    hard = _indexed(conn, org.id, "Hard", 0.001, 3)
    add_exposure(conn, soft, "Ursus", "beer", "safety_risk", _days_ago(10), confidence=0.79)
    add_exposure(conn, hard, "Ursus", "beer", "safety_risk", _days_ago(10), confidence=0.8)
    result = match_creators(conn, org.id, ["alcohol"], TODAY)
    assert [c.name for c in result.candidates] == ["Soft"]
    assert [e.name for e in result.excluded] == ["Hard"]
    asking = AskingBrand("Pepsi", (), (), 60, ("alcohol",))
    audits = audit_exposures(conn, org.id, [soft], asking, TODAY, "")
    assert audits[soft].severity == "soft_warning"


def test_stale_creator_has_no_activity_share(conn: sqlite3.Connection, org: Organization) -> None:
    steady = _indexed(conn, org.id, "Steady", 0.001, 3)
    stale = _indexed(conn, org.id, "Stale", 0.001, 0)
    for i in range(10):  # ten posts in one week, a year ago
        add_post(conn, stale, datetime(2025, 12, 12) - timedelta(days=i % 7))
    conn.commit()
    result = match_creators(conn, org.id, [], TODAY)
    # momentum 1.0 → 0.6667; momentum 0.5 → (0.15 + 0.075) / 0.45 = 0.5
    assert [(c.name, c.match_score) for c in result.candidates] == [
        ("Steady", 0.6667),
        ("Stale", 0.5),
    ]
    assert steady


def test_old_exclusion_hit_is_a_candidate(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _indexed(conn, org.id, "Former", 0.001, 3)
    add_exposure(conn, cid, "Ursus", "beer", "paid_ad", _days_ago(181))
    result = match_creators(conn, org.id, ["alcohol"], TODAY)
    assert [c.name for c in result.candidates] == ["Former"]
    assert result.excluded == []


def test_exclusion_is_org_scoped(conn: sqlite3.Connection, org: Organization) -> None:
    _indexed(conn, org.id, "Ours", 0.001, 3)
    other = create_org(conn, "Other Org")
    theirs = _indexed(conn, other.id, "Theirs", 0.001, 3)
    add_exposure(conn, theirs, "Ursus", "beer", "paid_ad", _days_ago(10))
    result = match_creators(conn, org.id, ["alcohol"], TODAY)
    assert [c.name for c in result.candidates] == ["Ours"]
    assert result.excluded == []


# --- select_tier1 ------------------------------------------------------------------------


def _candidate(cid: int, views: int) -> Candidate:
    """Priced at `views` / 1000 × €10."""
    return Candidate(cid, f"C{cid}", views, 10.0, 1.0 - cid / 100, ScoreParts())


def _audit(cid: int, level: Severity = "clean") -> CreatorAudit:
    findings = [] if level == "clean" else [Finding(severity=level, reason=level)]
    return CreatorAudit(cid, level, findings)


def _ids(items: list[PricedCandidate]) -> list[int]:
    return [p.candidate.creator_id for p in items]


def test_tier1_adds_in_score_order_within_budget() -> None:
    cands = [_candidate(1, 30_000), _candidate(2, 50_000), _candidate(3, 40_000)]
    pick = select_tier1(cands, {i: _audit(i) for i in (1, 2, 3)}, 800)
    assert _ids(pick.picked) == [1, 2]
    assert _ids(pick.benched) == [3]
    assert pick.benched[0].bench_reason == "over_budget"
    assert [p.price_eur for p in pick.picked] == [300.0, 500.0]
    assert pick.total_eur == 800.0


def test_tier1_skips_and_continues() -> None:
    cands = [_candidate(1, 70_000), _candidate(2, 50_000), _candidate(3, 10_000)]
    pick = select_tier1(cands, {i: _audit(i) for i in (1, 2, 3)}, 850)
    assert _ids(pick.picked) == [1, 3]
    assert _ids(pick.benched) == [2]
    assert pick.total_eur == 800.0


def test_tier1_never_picks_hard_block() -> None:
    cands = [_candidate(1, 10_000), _candidate(2, 10_000)]
    audits = {1: _audit(1, "hard_block"), 2: _audit(2, "soft_warning")}
    pick = select_tier1(cands, audits, 10_000)
    assert _ids(pick.blocked) == [1]
    assert _ids(pick.picked) == [2]
    assert pick.total_eur == 100.0
    assert pick.blocked[0].audit.findings[0].severity == "hard_block"


def test_tier1_zero_budget_and_missing_audit() -> None:
    pick = select_tier1([_candidate(1, 10_000)], {1: _audit(1)}, 0)
    assert pick.picked == []
    assert pick.total_eur == 0.0
    with pytest.raises(KeyError):
        select_tier1([_candidate(1, 10_000)], {}, 1000)


# --- The selection rule and creators wanted (#131) ---------------------------------------


def _cand(cid: int, score: float, price: float) -> Candidate:
    """Priced at `price`: 1000 views × a CPM of `price`."""
    return Candidate(cid, f"C{cid}", 1000, price, score, ScoreParts())


def _pick(cands: Sequence[Candidate], budget: float, wanted: int | None) -> Tier1Pick:
    audits = {c.creator_id: _audit(c.creator_id) for c in cands}
    return select_tier1(cands, audits, budget, wanted=wanted)


def _select(scores: Sequence[float], price: float, wanted: int | None = None) -> Tier1Pick:
    """Creators 1, 2, ... ranked in the given order, one price, a budget of 100 000."""
    cands = [_cand(i, score, price) for i, score in enumerate(scores, start=1)]
    return _pick(cands, 100_000.0, wanted)


def _select_prices(prices: Sequence[float], budget: float, wanted: int | None = None) -> Tier1Pick:
    """Creators 1, 2, ... ranked in the given order, each a good fit, at the given prices."""
    cands = [_cand(i, 0.9 - i / 100, price) for i, price in enumerate(prices, start=1)]
    return _pick(cands, budget, wanted)


def test_good_fits_only_at_most_six() -> None:
    scores = [0.9, 0.8, 0.7, 0.65, 0.62, 0.61, 0.60, 0.5]
    pick = _select(scores, price=1000.0)
    assert [p.candidate.creator_id for p in pick.picked] == [1, 2, 3, 4, 5, 6]
    assert [(p.candidate.creator_id, p.bench_reason) for p in pick.benched] == [
        (7, "not_needed"),
        (8, "weak_fit"),
    ]
    assert pick.note is None


def test_no_strong_fit_takes_the_top_three() -> None:
    pick = _select([0.55, 0.5, 0.4, 0.3], price=1000.0)
    assert [p.candidate.creator_id for p in pick.picked] == [1, 2, 3]
    assert pick.benched[0].bench_reason == "weak_fit"
    assert pick.note == "No strong fit: these are the closest"


def test_good_fits_stay_within_the_budget() -> None:
    pick = _select_prices([60_000.0, 50_000.0, 30_000.0], budget=100_000.0)
    assert [p.candidate.creator_id for p in pick.picked] == [1, 3]
    assert [(p.candidate.creator_id, p.bench_reason) for p in pick.benched] == [(2, "over_budget")]


def test_a_blocked_creator_is_not_a_fallback() -> None:
    cands = [_cand(1, 0.9, 1000.0), _cand(2, 0.4, 1000.0)]
    audits = {1: _audit(1, "hard_block"), 2: _audit(2)}
    pick = select_tier1(cands, audits, 100_000.0)
    assert _ids(pick.blocked) == [1]
    assert _ids(pick.picked) == [2]
    assert pick.note == "No strong fit: these are the closest"


def test_good_fits_all_over_budget_fall_back_to_the_affordable_closest() -> None:
    # Creator 1 is a good fit (0.7) but costs more than the budget; the others are weak.
    cands = [_cand(1, 0.7, 500_000.0), _cand(2, 0.5, 1000.0), _cand(3, 0.4, 1000.0)]
    audits = {c.creator_id: _audit(c.creator_id) for c in cands}
    pick = select_tier1(cands, audits, 5000.0)
    assert [p.candidate.creator_id for p in pick.picked] == [2, 3]
    assert pick.note == "No strong fit: these are the closest"
    assert [(p.candidate.creator_id, p.bench_reason) for p in pick.benched] == [(1, "weak_fit")]


def test_nobody_affordable_stays_empty_with_the_budget_reasons() -> None:
    cands = [_cand(1, 0.7, 500_000.0), _cand(2, 0.5, 400_000.0)]
    audits = {c.creator_id: _audit(c.creator_id) for c in cands}
    pick = select_tier1(cands, audits, 5000.0)
    assert pick.picked == [] and pick.note is None
    assert {p.bench_reason for p in pick.benched} == {"over_budget", "weak_fit"}


def test_a_good_fit_within_budget_means_no_fallback() -> None:
    cands = [_cand(1, 0.7, 500_000.0), _cand(2, 0.65, 1000.0), _cand(3, 0.5, 1000.0)]
    audits = {c.creator_id: _audit(c.creator_id) for c in cands}
    pick = select_tier1(cands, audits, 5000.0)
    assert [p.candidate.creator_id for p in pick.picked] == [2]
    assert pick.note is None


def test_no_candidates_no_note() -> None:
    pick = select_tier1([], {}, 1000.0)
    assert (pick.picked, pick.benched, pick.note) == ([], [], None)


def test_wanted_five_ignores_the_good_fit_line() -> None:
    pick = _select([0.9, 0.5, 0.4, 0.3, 0.2, 0.1], price=1000.0, wanted=5)
    assert len(pick.picked) == 5 and pick.benched[0].bench_reason == "not_needed"


def test_wanted_three_skips_the_one_over_budget() -> None:
    pick = _select_prices([30000.0, 30000.0, 5000.0, 5000.0], budget=40000.0, wanted=3)
    assert [p.candidate.creator_id for p in pick.picked] == [1, 3, 4]
    assert pick.benched[0].bench_reason == "over_budget" and pick.note is None


def test_wanted_five_with_three_that_fit_says_so() -> None:
    pick = _select_prices([10000.0, 10000.0, 10000.0, 50000.0, 50000.0], budget=30000.0, wanted=5)
    assert pick.note == "Only 3 of the 5 creators wanted fit this brief and budget"


def test_parse_reads_creators_wanted(conn: sqlite3.Connection, org: Organization) -> None:
    fake = FakeClient(_brief(creators_wanted=5))
    brief = parse_brief(conn, org.id, "Căutăm 5 creatori pentru Pepsi", client=fake)
    assert brief.creators_wanted == 5
    assert "creators_wanted" in fake.calls[0][0]  # the prompt asks for it


def test_parse_without_a_number_leaves_it_empty(
    conn: sqlite3.Connection, org: Organization
) -> None:
    brief = parse_brief(conn, org.id, "brief", client=FakeClient(_brief()))
    assert brief.creators_wanted is None


def test_parse_reads_the_objective_stage(conn: sqlite3.Connection, org: Organization) -> None:
    """G1: the model's stage lands on the parsed brief; the prompt asks for it."""
    fake = FakeClient(
        _brief(objectives=["asociere cu momente de petrecere"], objective_stage="awareness")
    )
    brief = parse_brief(conn, org.id, "Pepsi: asociere cu momente de petrecere", client=fake)
    assert brief.objective_stage == "awareness"
    assert "objective_stage" in fake.calls[0][0]


def test_parse_without_a_stage_leaves_it_empty(conn: sqlite3.Connection, org: Organization) -> None:
    brief = parse_brief(conn, org.id, "brief", client=FakeClient(_brief()))
    assert brief.objective_stage is None


def test_the_stage_is_not_part_of_the_brief_key() -> None:
    offer = sample_offer()
    keys = {
        brief_key(
            offer.model_copy(
                update={
                    "parsed_brief": offer.parsed_brief.model_copy(update={"objective_stage": stage})
                }
            )
        )
        for stage in (None, "awareness", "consideration", "conversion")
    }
    assert len(keys) == 1


def test_old_offer_loads_without_bench_reason(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_offer(conn, org.id, sample_offer())
    tier1 = json.loads(saved.tier1.model_dump_json())
    for creator in tier1["creators"]:
        for key in ("bench_reason", "brand_fit", "brand_fit_reason"):
            del creator[key]
        del creator["score_parts"]["brand_fit"]
    brief = json.loads(saved.parsed_brief.model_dump_json())
    del brief["creators_wanted"]
    del brief["objective_stage"]
    conn.execute(
        "UPDATE offers SET tier1_json = ?, parsed_brief_json = ?, selection_note = NULL"
        " WHERE id = ?",
        (json.dumps(tier1), json.dumps(brief), saved.id),
    )
    conn.commit()
    offer = get_offer(conn, org.id, saved.id)
    assert offer is not None
    benched = [c for c in offer.tier1.creators if not c.included]
    assert benched and all(c.bench_reason is None for c in benched)
    assert all(c.brand_fit is None for c in offer.tier1.creators)
    assert offer.selection_note is None and offer.parsed_brief.creators_wanted is None
    assert offer.parsed_brief.objective_stage is None  # G5: "Not set"


def test_selection_note_and_bench_reasons_are_saved(
    conn: sqlite3.Connection, org: Organization
) -> None:
    base = sample_offer()
    creators = [
        c if c.included else c.model_copy(update={"bench_reason": "weak_fit"})
        for c in base.tier1.creators
    ]
    tier1 = base.tier1.model_copy(update={"creators": creators})
    offer = base.model_copy(
        update={"tier1": tier1, "selection_note": "No strong fit: these are the closest"}
    )
    saved = save_offer(conn, org.id, offer)
    loaded = get_offer(conn, org.id, saved.id)
    assert loaded is not None
    assert loaded.selection_note == "No strong fit: these are the closest"
    assert [c.bench_reason for c in loaded.tier1.creators if not c.included] == ["weak_fit"]


# --- Match score v2: audience fit and the under-18 limit (#17) ---------------------------


def _audience(
    ages: dict[str, float], source: str = "estimated", confidence: float = 0.9
) -> Audience:
    return Audience.model_validate(
        {
            "source": source,
            "age_band_shares": ages,
            "country_shares": {"RO": 1.0},
            "language_mix": {"ro": 1.0},
            "confidence": confidence,
        }
    )


def test_match_uses_verified_over_estimate(conn: sqlite3.Connection, org: Organization) -> None:
    cid = _indexed(conn, org.id, "Both", 0.001, 3)
    store_estimate(conn, cid, _audience({"18-24": 0.2, "35+": 0.8}))
    conn.execute(
        "UPDATE creators SET verified_audience_json = ? WHERE id = ?",
        (_audience({"18-24": 0.9, "35+": 0.1}, "verified").model_dump_json(), cid),
    )
    conn.commit()
    [c] = match_creators(conn, org.id, [], TODAY, target_age_bands=["18-24"]).candidates
    assert c.score_parts.audience_fit == 0.9


def test_match_score_blend(conn: sqlite3.Connection, org: Organization) -> None:
    fit = _indexed(conn, org.id, "Fit", 0.002, 5)
    _indexed(conn, org.id, "Unknown", 0.002, 5)
    # ages 0.7 in the target bands × RO 0.8 = 0.56
    store_estimate(
        conn,
        fit,
        Audience(
            source="estimated",
            age_band_shares={"13-17": 0.2, "18-24": 0.5, "25-34": 0.2, "35+": 0.1},
            country_shares={"RO": 0.8, "IT": 0.1, "OTHER": 0.1},
            language_mix={"ro": 1.0},
        ),
    )
    result = match_creators(
        conn, org.id, [], TODAY, target_age_bands=["18-24", "25-34"], target_countries=["RO"]
    )
    scores = {c.name: (c.match_score, c.score_parts) for c in result.candidates}
    # round((0.30 × 0.56 + 0.15 × 1.0) / 0.45, 4) = 0.7067; unknown: 0.30 / 0.45 = 0.6667
    assert scores["Fit"][0] == 0.7067
    assert scores["Fit"][1].audience_fit == pytest.approx(0.56)
    assert scores["Unknown"] == (0.6667, ScoreParts(audience_fit=None, engagement_momentum=1.0))
    assert [c.name for c in result.candidates] == ["Fit", "Unknown"]


def test_match_under18_limit_excludes(conn: sqlite3.Connection, org: Organization) -> None:
    teen = _indexed(conn, org.id, "Teen", 0.002, 5)
    adult = _indexed(conn, org.id, "Adult", 0.001, 3)
    store_estimate(conn, teen, _audience({"13-17": 0.34, "18-24": 0.66}))
    store_estimate(conn, adult, _audience({"13-17": 0.05, "18-24": 0.95}))
    result = match_creators(conn, org.id, [], TODAY, under18_limit=0.10)
    assert [c.name for c in result.candidates] == ["Adult"]
    [x] = result.audience_excluded
    assert (x.creator_id, x.name, x.under18_share, x.limit) == (teen, "Teen", 0.34, 0.10)
    assert (x.source, x.confidence) == ("estimated", 0.9)
    # Adult is now the only one in the pool, so its momentum is the best: 1.0.
    assert result.candidates[0].score_parts.engagement_momentum == 1.0
    assert match_creators(conn, org.id, [], TODAY).audience_excluded == []


def test_match_unknown_audience_not_excluded_by_limit(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _indexed(conn, org.id, "Mystery", 0.001, 3)
    result = match_creators(conn, org.id, [], TODAY, under18_limit=0.10)
    assert [(c.name, c.score_parts.audience_fit) for c in result.candidates] == [("Mystery", None)]
    assert result.audience_excluded == []


def test_match_low_confidence_estimate_is_a_soft_warning_not_a_block(
    conn: sqlite3.Connection, org: Organization
) -> None:
    teen = _indexed(conn, org.id, "Teen", 0.002, 5)
    store_estimate(conn, teen, _audience({"13-17": 0.11, "18-24": 0.89}, confidence=0.1))
    result = match_creators(conn, org.id, [], TODAY, under18_limit=0.10)
    assert result.audience_excluded == []
    [c] = result.candidates
    assert c.audience is not None and c.audience.source == "estimated"
    [note] = c.notes
    assert "11%" in note and "low confidence" in note


def test_match_verified_audience_blocks_whatever_the_confidence(
    conn: sqlite3.Connection, org: Organization
) -> None:
    teen = _indexed(conn, org.id, "Teen", 0.002, 5)
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified' WHERE id = ?",
        (_audience({"13-17": 0.3, "18-24": 0.7}, "verified", 0.1).model_dump_json(), teen),
    )
    assert [
        x.name
        for x in match_creators(conn, org.id, [], TODAY, under18_limit=0.10).audience_excluded
    ] == ["Teen"]


def test_match_missing_13_17_band_is_unknown_with_a_warning(
    conn: sqlite3.Connection, org: Organization
) -> None:
    cid = _indexed(conn, org.id, "NoBand", 0.001, 3)
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_source = 'verified' WHERE id = ?",
        (_audience({"18-24": 0.6, "25-34": 0.4}, "verified").model_dump_json(), cid),
    )
    result = match_creators(conn, org.id, [], TODAY, under18_limit=0.10)
    assert result.audience_excluded == []
    assert result.candidates[0].notes == ("Under-18 share unknown (no audience data)",)


def test_match_unknown_audience_warns_only_when_a_limit_applies(
    conn: sqlite3.Connection, org: Organization
) -> None:
    _indexed(conn, org.id, "Mystery", 0.001, 3)
    assert match_creators(conn, org.id, [], TODAY).candidates[0].notes == ()
    limited = match_creators(conn, org.id, [], TODAY, under18_limit=0.10)
    assert limited.candidates[0].notes == ("Under-18 share unknown (no audience data)",)


# --- select_tier2 ------------------------------------------------------------------------
# Budget €10,000 × 2.2 → cap €22,000; Tier 1 total €9,000.


def vault_slot(slot_id: int, value: float, category: str = "soft_drinks") -> Slot:
    return Slot(
        id=slot_id,
        production_id=1,
        production_title="Film",
        production_type="film",
        scene_number=slot_id,
        scene_heading="INT. KITCHEN - DAY",
        category=category,
        safety_flag=False,
        value_eur=value,
        status="published",
        is_internal=False,
        source_lines=[],
        suggested_brands=[],
        blocked_brands=[],
        previews=[],
        offer_ids=[],
    )


def owned_event(event_id: str, price: float) -> InternalAsset:
    return InternalAsset(
        id=event_id, kind="owned_event", name=event_id, description="d", price_eur=price
    )


def test_select_tier2_slots_then_events_within_cap() -> None:
    pick = select_tier2(
        9000.0, [vault_slot(1, 6000), vault_slot(2, 5000)], [owned_event("e", 2000)], 10_000
    )
    assert [s.id for s in pick.slots] == [1, 2]
    assert [a.id for a in pick.internal_assets] == ["e"]
    assert pick.total_eur == 22000.0 == pick.cap_eur


def test_select_tier2_skips_what_does_not_fit() -> None:
    pick = select_tier2(9000.0, [], [owned_event("big", 15000), owned_event("small", 4000)], 10_000)
    assert [a.id for a in pick.internal_assets] == ["small"]
    assert pick.total_eur == 13000.0


def test_select_tier2_nothing_fits_equals_tier1() -> None:
    pick = select_tier2(9000.0, [], [owned_event("big", 20000)], 10_000)
    assert pick.slots == [] and pick.internal_assets == []
    assert pick.total_eur == 9000.0


def test_select_tier2_total_is_cent_exact() -> None:
    pick = select_tier2(0.1, [vault_slot(1, 0.2)], [owned_event("e", 0.3)], 100)
    assert pick.total_eur == 0.6


def test_match_creators_uses_affinity_and_tone(conn: sqlite3.Connection, org: Organization) -> None:
    a = _indexed(conn, org.id, "Alpha", 0.001, 3)
    b = _indexed(conn, org.id, "Bravo", 0.001, 3)
    result = match_creators(
        conn, org.id, [], TODAY, affinities={a: 0.5, b: 0.5}, tone_fits={b: 1.0}
    )
    assert [c.name for c in result.candidates] == ["Bravo", "Alpha"]
    by_name = {c.name: c for c in result.candidates}
    assert by_name["Bravo"].score_parts.tone_fit == 1.0
    assert by_name["Bravo"].score_parts.category_affinity == 0.5
    assert by_name["Alpha"].score_parts.tone_fit is None


FORCED = Finding(severity="hard_block", reason="Ran Wolt's paid campaign: blocked")


def test_force_blocks_puts_the_finding_first_and_blocks() -> None:
    warning = Finding(severity="soft_warning", reason="organic mention")
    audits = {1: CreatorAudit(1, "soft_warning", [warning]), 2: CreatorAudit(2, "clean", [])}
    forced = force_blocks(audits, {1: FORCED, 99: FORCED})
    assert forced[1].severity == "hard_block"
    assert forced[1].findings == [FORCED, warning]
    assert forced[2] == audits[2]
    assert set(forced) == {1, 2}
    assert audits[1].severity == "soft_warning"  # the input is not changed


def test_forced_block_leaves_tier1() -> None:
    audits = force_blocks({1: CreatorAudit(1, "clean", [])}, {1: FORCED})
    candidate = Candidate(1, "Ana", 100_000, 10.0, 0.9, ScoreParts())
    pick = select_tier1([candidate], audits, 100_000)
    assert pick.picked == [] and [p.candidate.creator_id for p in pick.blocked] == [1]


# --- premium refusals (#89) --------------------------------------------------------------


def test_match_premium_refusal_is_not_a_candidate(
    conn: sqlite3.Connection, org: Organization
) -> None:
    alpha = _indexed(conn, org.id, "Alpha", 0.002, 3)
    _indexed(conn, org.id, "Bravo", 0.002, 3)
    make_premium(conn, alpha, 15000, ["betting"])

    betting = match_creators(conn, org.id, [], TODAY, category="betting")
    assert alpha not in [c.creator_id for c in betting.candidates]
    assert [(r.creator_id, r.category) for r in betting.refused] == [(alpha, "betting")]
    assert betting.refused[0].terms.base_fee_eur == 15000

    beer = match_creators(conn, org.id, [], TODAY, category="beer")
    assert alpha in [c.creator_id for c in beer.candidates]
    assert beer.refused == []


def test_refusal_counts_for_a_cpm_creator(conn: sqlite3.Connection, org: Organization) -> None:
    alpha = _indexed(conn, org.id, "Alpha", 0.002, 3)
    conn.execute(
        "UPDATE creators SET is_premium = 0, default_cpm_eur = 12.0,"
        " refused_categories_json = '[\"betting\"]' WHERE id = ?",
        (alpha,),
    )
    conn.commit()
    result = match_creators(conn, org.id, [], TODAY, category="betting")
    assert alpha not in [c.creator_id for c in result.candidates]
    assert [(r.creator_id, r.category) for r in result.refused] == [(alpha, "betting")]
    refused = result.refused[0]
    assert (refused.terms.base_fee_eur, refused.default_cpm_eur) == (None, 12.0)


def test_ledger_exclusion_wins_over_refusal(
    conn: sqlite3.Connection, org: Organization
) -> None:  # Review Focus 4
    alpha = _indexed(conn, org.id, "Alpha", 0.002, 3)
    make_premium(conn, alpha, 15000, ["betting"])
    add_exposure(conn, alpha, "Ursus", "beer", "paid_ad", _days_ago(4))
    result = match_creators(conn, org.id, ["alcohol"], TODAY, category="betting")
    assert [e.creator_id for e in result.excluded] == [alpha]
    assert result.refused == []
    assert alpha not in [c.creator_id for c in result.candidates]


# --- Layer 3: an organic competitor sighting in an offer (AC-04, second half) --------------


class AlwaysCoke:
    @property
    def model_id(self) -> str:
        return "fake-vision"

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        return COKE_TILE_4


def test_organic_competitor_frame_gives_soft_warning_and_creator_stays(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    def which(name: str) -> str:
        return f"/bin/{name}"

    monkeypatch.setattr(contact_sheet.shutil, "which", which)
    coke = [Brand("Coca-Cola", "soft_drinks", (BrandTerm("Coca-Cola", "Coca-Cola", "word"),))]
    recent, old = _creator(conn, org.id, "Selly"), _creator(conn, org.id, "Theo")
    add_post(conn, recent, _days_ago(10))
    add_post(conn, old, _days_ago(91))
    conn.commit()
    for cid in (recent, old):
        detect_visual_creator(conn, org.id, cid, brands=coke, client=AlwaysCoke(), run=FakeTools())

    audits = audit_exposures(conn, org.id, [recent, old], PEPSI, TODAY, "http://x/")
    assert audits[recent].severity == "soft_warning"
    (finding,) = audits[recent].findings
    assert finding.exposure is not None
    assert finding.exposure.exposure_type == "organic_visual"
    frame = finding.exposure.evidence_frame_url
    assert frame is not None
    assert frame.startswith("http://x/media/sheets/tiktok-v") and frame.endswith("/frame_4.jpg")
    assert audits[old].findings == [] and audits[old].severity == "clean"

    cands = [
        Candidate(recent, "Selly", 10_000, 10.0, 0.9, ScoreParts()),
        Candidate(old, "Theo", 10_000, 10.0, 0.8, ScoreParts()),
    ]
    pick = select_tier1(cands, audits, 10_000)
    assert [p.candidate.creator_id for p in pick.picked] == [recent, old]
    assert pick.blocked == []
