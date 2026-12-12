"""Inbound Deal Room nodes: a pasted brief becomes a `ParsedBrief`, the brand's competitors
come from the org's catalog, every candidate's ledger is audited for the brand, creators are
ranked and Tier 1 is picked within budget. Plain functions for now; #11 wires them into
LangGraph."""

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.models.schemas import CompetitorExpansion, Finding, ParsedBrief, Severity
from app.services.creators import DEFAULT_COOLDOWN_DAYS, EXPOSURE_SELECT, exposure_from_row
from app.services.llm import ModelClient, call_llm
from app.services.orgs import catalog_categories, find_sponsor
from app.services.severity import AskingBrand, creator_severity, finding_order, severity

_NUMBER = re.compile(r"\d[\d.,]*\d|\d")
_GROUPED = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_CURRENCY = re.compile(r"€|\beur\b|\beuro", re.IGNORECASE)
_MULTIPLIER = re.compile(r"\s?(k|mii)\b", re.IGNORECASE)


def _amount(token: str) -> float | None:
    """A Romanian or English number: "40.000" and "40,000" are 40000, "1,5" is 1.5."""
    if _GROUPED.fullmatch(token):
        return float(re.sub(r"[.,]", "", token))
    try:
        return float(token.replace(",", "."))
    except ValueError:
        return None


def _states_euro_budget(text: str, budget: float) -> bool:
    """True if `text` has `budget` written next to EUR, € or euro."""
    for match in _NUMBER.finditer(text):
        value = _amount(match.group())
        if value is None:
            continue
        end = match.end()
        multiplier = _MULTIPLIER.match(text, end)
        if multiplier:
            value *= 1000
            end = multiplier.end()
        if abs(value - budget) > 0.005:
            continue
        before = text[max(0, match.start() - 8) : match.start()]
        after = text[end : end + 10]
        if _CURRENCY.search(before) or _CURRENCY.search(after):
            return True
    return False


def parse_brief(
    conn: sqlite3.Connection, org_id: int, text: str, *, client: ModelClient | None = None
) -> ParsedBrief:
    """Parses brief text with the fast tier. A brand found in the catalog takes the catalog's
    spelling and category; otherwise a category outside the catalog becomes null. A budget the
    text does not state in euros becomes null."""
    categories = catalog_categories(conn, org_id)
    brief = call_llm(
        "parse_brief",
        text,
        ParsedBrief,
        client=client,
        variables={"categories": ", ".join(categories) or "(none)"},
    )
    sponsor = find_sponsor(conn, org_id, brief.brand) if brief.brand else None
    if sponsor is not None:
        brand, category = sponsor.brand, sponsor.category
    else:
        brand = brief.brand
        category = brief.category if brief.category in categories else None
    budget = brief.budget_eur
    if budget is not None and not _states_euro_budget(text, budget):
        budget = None
    return brief.model_copy(
        update={
            "brand": brand,
            "category": category,
            "budget_eur": budget,
            "target_countries": [c.strip().upper() for c in brief.target_countries],
        }
    )


def expand_competitors(
    conn: sqlite3.Connection, org_id: int, brand: str | None
) -> CompetitorExpansion | None:
    """The brand's competitor set from the org's catalog, or None if the brand is unknown.
    No LLM: the fallback for unknown brands comes in #51."""
    sponsor = find_sponsor(conn, org_id, brand) if brand else None
    if sponsor is None:
        return None
    return CompetitorExpansion(
        category=sponsor.category,
        competitors=sponsor.competitors,
        adjacent_categories=sponsor.adjacent_categories,
        cooldown_days=sponsor.cooldown_days,
        name_variants=sponsor.name_variants,
    )


def asking_brand(
    brief: ParsedBrief,
    expansion: CompetitorExpansion | None,
    competitors: Sequence[str] | None = None,
) -> AskingBrand:
    """The run's brand for severity. `competitors` (the user's chips) replaces the catalog's
    list. An unknown brand has no competitors and the default cooldown."""
    if brief.brand is None:
        raise ValueError("the brief needs a brand")
    listed = (
        competitors if competitors is not None else (expansion.competitors if expansion else [])
    )
    return AskingBrand(
        brand=brief.brand,
        name_variants=tuple(expansion.name_variants) if expansion else (),
        competitors=tuple(listed),
        cooldown_days=expansion.cooldown_days if expansion else DEFAULT_COOLDOWN_DAYS,
        exclusions=tuple(brief.exclusions),
    )


@dataclass
class CreatorAudit:
    creator_id: int
    severity: Severity
    findings: list[Finding]  # worst first, newest first within a level


def audit_exposures(
    conn: sqlite3.Connection,
    org_id: int,
    creator_ids: Sequence[int],
    asking: AskingBrand,
    today: date,
    media_base: str,
) -> dict[int, CreatorAudit]:
    """Every candidate's ledger, read in one query inside the org, judged for the asking
    brand. Every id gets an entry: `clean` with no findings when nothing is relevant."""
    findings: dict[int, list[Finding]] = {cid: [] for cid in creator_ids}
    if creator_ids:
        marks = ", ".join("?" for _ in creator_ids)
        rows = conn.execute(
            EXPOSURE_SELECT + f" WHERE c.org_id = ? AND b.creator_id IN ({marks})"
            " ORDER BY b.posted_at DESC, b.id DESC",
            (org_id, *creator_ids),
        ).fetchall()
        for row in rows:
            finding = severity(exposure_from_row(row, media_base), asking, today)
            if finding is not None:
                findings[row["creator_id"]].append(finding)
    audits: dict[int, CreatorAudit] = {}
    for cid, found in findings.items():
        found.sort(key=finding_order)
        audits[cid] = CreatorAudit(cid, creator_severity(found), found)
    return audits
