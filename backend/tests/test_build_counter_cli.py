import sqlite3

import pytest

from app.api import creators as creators_api
from app.api import deps
from app.graphs.radar import run_scan
from app.models.schemas import Finding, Offer, Organization, RunEvent
from app.services.llm import Tier
from app.services.offers import get_offer
from app.services.radar import list_campaigns
from scripts import build_counter as cli
from tests.test_inbound import Unreachable
from tests.test_inbound_graph import priced_creator
from tests.test_llm import FakeClient
from tests.test_radar import TODAY
from tests.test_radar_graph import ANSWER, seed_wolt_campaign


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_env", lambda: None)
    monkeypatch.setattr(creators_api, "today", lambda: TODAY)

    def unreachable(tier: Tier) -> Unreachable:
        return Unreachable()

    monkeypatch.setattr(deps, "client_for", unreachable)


def test_cli_builds_the_top_opportunity_and_checks_the_blocks(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    assert cli.main(["--org", org.slug]) == 0
    out = capsys.readouterr().out
    assert "OPPORTUNITY" in out and "Glovo vs Wolt" in out
    assert "build_synthetic_brief | done" in out
    assert "save_offer | done" in out
    assert "blocked: OK" in out and "prices: OK" in out and "fit: OK" in out
    assert "duration: " in out
    assert "target: 18-24, 25-34, RO" in out
    [campaign] = list_campaigns(conn, org.id, "/")
    row = conn.execute("SELECT source, source_campaign_id FROM offers").fetchone()
    assert (row["source"], row["source_campaign_id"]) == ("radar", campaign.id)


def test_cli_without_opportunities_exits_1(
    conn: sqlite3.Connection, org: Organization, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--org", org.slug]) == 1
    assert "no opportunities in the radar feed" in capsys.readouterr().out


def test_cli_unknown_org_exits_2(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--org", "nope"]) == 2
    assert "unknown organization: nope" in capsys.readouterr().out


def test_check_blocked_reports_a_rival_in_tier1(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    assert cli.main(["--org", org.slug]) == 0
    [campaign] = list_campaigns(conn, org.id, "/")
    offer_id = conn.execute("SELECT id FROM offers").fetchone()["id"]
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    ana = next(c for c in offer.excluded if c.name == "Ana")
    leaked = offer.model_copy(update={"tier1": offer.tier1.model_copy(update={"creators": [ana]})})
    assert cli.check_blocked(conn, org.id, campaign, leaked) == "FAIL Ana is in Tier 1"
    unblocked = offer.model_copy(update={"excluded": []})
    assert cli.check_blocked(conn, org.id, campaign, unblocked).endswith(
        "is indexed but not excluded"
    )


def test_check_blocked_accepts_evidence_that_is_not_the_first_finding(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_wolt_campaign(conn, org)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    assert cli.main(["--org", org.slug]) == 0
    [campaign] = list_campaigns(conn, org.id, "/")
    offer_id = conn.execute("SELECT id FROM offers").fetchone()["id"]
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    under18 = Finding(severity="hard_block", reason="Under-18 audience over the limit")
    reordered = [
        c.model_copy(update={"findings": [under18, *c.findings]}) if c.name == "Ana" else c
        for c in offer.excluded
    ]
    assert (
        cli.check_blocked(conn, org.id, campaign, offer.model_copy(update={"excluded": reordered}))
        == "OK"
    )
    bare = [
        c.model_copy(update={"findings": [under18]}) if c.name == "Ana" else c
        for c in offer.excluded
    ]
    assert (
        cli.check_blocked(conn, org.id, campaign, offer.model_copy(update={"excluded": bare}))
        == "FAIL Ana is blocked without evidence"
    )


def test_cli_scans_and_picks_by_brand_and_kind(
    conn: sqlite3.Connection,
    org: Organization,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_wolt_campaign(conn, org)
    priced_creator(conn, org.id, "Roster", 100_000, 10.0)
    summary = FakeClient([ANSWER])

    def scripted(tier: Tier) -> FakeClient:
        return summary

    monkeypatch.setattr(deps, "client_for", scripted)
    args = ["--org", org.slug, "--scan", "--brand", "Wolt", "--kind", "same_brand"]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "SCAN 200" in out
    assert "Wolt's next wave" in out
    assert "[in ] Roster" in out
    assert "fit: OK" in out


def _fit_offer(conn: sqlite3.Connection, org: Organization) -> tuple[list[RunEvent], Offer]:
    seed_wolt_campaign(conn, org)
    priced_creator(conn, org.id, "Roster", 100_000, 10.0)
    run_scan(org.id, TODAY, FakeClient([ANSWER]))
    assert cli.main(["--org", org.slug]) == 0
    offer_id = conn.execute("SELECT id FROM offers").fetchone()["id"]
    offer = get_offer(conn, org.id, offer_id)
    assert offer is not None
    n = sum(c.included for c in offer.tier1.creators)
    detail = f"{n} creator{'' if n == 1 else 's'} in Tier 1 · 0 over budget"
    return [RunEvent(step="assemble_offer", status="done", detail=detail)], offer


def test_check_fit_flags_a_missing_why_target_or_count(
    conn: sqlite3.Connection, org: Organization
) -> None:
    events, offer = _fit_offer(conn, org)
    assert offer.tier1.creators
    assert cli.check_fit(events, offer) == "OK"
    first = offer.tier1.creators[0]
    no_why = offer.model_copy(
        update={
            "tier1": offer.tier1.model_copy(
                update={"creators": [first.model_copy(update={"why": []})]}
            )
        }
    )
    assert cli.check_fit(events, no_why) == f"FAIL {first.name} has no why"
    no_target = offer.model_copy(
        update={
            "parsed_brief": offer.parsed_brief.model_copy(
                update={"target_age_bands": [], "target_countries": []}
            )
        }
    )
    assert cli.check_fit(events, no_target) == "FAIL the brief has no target audience"
    wrong = [RunEvent(step="assemble_offer", status="done", detail="35 creators in Tier 1 · x")]
    assert cli.check_fit(wrong, offer).startswith("FAIL assemble says")
