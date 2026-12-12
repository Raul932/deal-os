"""Inbound Deal Room nodes: a pasted brief becomes a `ParsedBrief`, the brand's competitors
come from the org's catalog, every candidate's ledger is audited for the brand, creators are
ranked and Tier 1 is picked within budget. Plain functions for now; #11 wires them into
LangGraph."""

import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.config import PricingConfig, load_pricing
from app.models.schemas import CompetitorExpansion, Finding, ParsedBrief, ScoreParts, Severity
from app.services.creators import (
    DEFAULT_COOLDOWN_DAYS,
    EXPOSURE_SELECT,
    exposure_from_row,
)
from app.services.llm import ModelClient, call_llm
from app.services.orgs import catalog_categories, find_sponsor, fold
from app.services.pricing import creator_cpm, creator_price, offer_total
from app.services.severity import (
    SAFETY_HARD_CONFIDENCE,
    SAFETY_WINDOW_DAYS,
    AskingBrand,
    age_days,
    creator_severity,
    excluded_categories,
    finding_order,
    matching_exclusion,
    severity,
)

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
    conn: sqlite3.Connection,
    org_id: int,
    brief: ParsedBrief,
    expansion: CompetitorExpansion | None,
    competitors: Sequence[str] | None = None,
) -> AskingBrand:
    """The run's brand for severity. `competitors` (the user's chips) replaces the catalog's
    list. The brand and every competitor are resolved through the org's catalog, so their
    canonical names and name variants all match the ledger's spelling. An unknown brand has
    no competitors and the default cooldown."""
    if brief.brand is None:
        raise ValueError("the brief needs a brand")
    listed = (
        competitors if competitors is not None else (expansion.competitors if expansion else [])
    )
    own = find_sponsor(conn, org_id, brief.brand)
    brand = own.brand if own else brief.brand
    names = [*(expansion.name_variants if expansion else []), *(own.name_variants if own else [])]
    competitor_names: list[str] = []
    cooldowns: dict[str, int] = {}
    for listed_name in listed:
        rival = find_sponsor(conn, org_id, listed_name)
        spellings = [listed_name, *((rival.brand, *rival.name_variants) if rival else ())]
        competitor_names.extend(spellings)
        if rival:
            cooldowns.update({fold(n): rival.cooldown_days for n in spellings})
    return AskingBrand(
        brand=brand,
        name_variants=tuple(dict.fromkeys(n for n in names if fold(n) != fold(brand))),
        competitors=tuple(dict.fromkeys(competitor_names)),
        cooldown_days=expansion.cooldown_days if expansion else DEFAULT_COOLDOWN_DAYS,
        exclusions=tuple(brief.exclusions),
        competitor_cooldowns=cooldowns,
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


@dataclass(frozen=True)
class Candidate:
    creator_id: int
    name: str
    median_views_10: int
    default_cpm_eur: float | None
    match_score: float
    score_parts: ScoreParts


@dataclass(frozen=True)
class ExcludedCreator:
    creator_id: int
    name: str
    exclusion: str  # the brief's tag that matched
    exposure_id: int


@dataclass
class MatchResult:
    candidates: list[Candidate]  # ranked, best first
    excluded: list[ExcludedCreator]
    not_indexed: list[str]  # names


def _share(value: float | None, best: float) -> float:
    return (value or 0.0) / best if best > 0 else 0.0


ACTIVITY_WINDOW_DAYS = 28


def recent_posts_per_week(conn: sqlite3.Connection, creator_id: int, today: date) -> float:
    """Posts per week over the 28 days ending `today`, so a creator gone quiet scores 0."""
    start = (today - timedelta(days=ACTIVITY_WINDOW_DAYS - 1)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM content_items"
        " WHERE creator_id = ? AND posted_at >= ? AND posted_at < ?",
        (creator_id, start, end),
    ).fetchone()
    return row["n"] / (ACTIVITY_WINDOW_DAYS / 7)


def match_creators(
    conn: sqlite3.Connection, org_id: int, exclusions: Sequence[str], today: date
) -> MatchResult:
    """The org's indexed creators ranked on engagement momentum (first version of the match
    score). A creator with a ledger exposure in an excluded category within 180 days is not a
    candidate, except for a `safety_risk` below the Hard Block confidence: that one stays a
    candidate and the audit rates it a Soft Warning.
    Ties are broken by name, then id, so the ranking is deterministic."""
    rows = conn.execute(
        "SELECT id, name, median_views_10, comments_to_views, default_cpm_eur FROM creators"
        " WHERE org_id = ? ORDER BY name COLLATE NOCASE, id",
        (org_id,),
    ).fetchall()
    not_indexed = [r["name"] for r in rows if r["median_views_10"] is None]
    indexed = [r for r in rows if r["median_views_10"] is not None]

    indexed_ids = {r["id"] for r in indexed}
    hits: dict[int, ExcludedCreator] = {}
    categories = sorted(excluded_categories(exclusions))
    if categories and indexed:
        marks = ", ".join("?" for _ in categories)
        exposure_rows = conn.execute(
            "SELECT b.id, b.creator_id, c.name, b.category, b.posted_at"
            " FROM brand_exposures b JOIN creators c ON c.id = b.creator_id"
            f" WHERE c.org_id = ? AND LOWER(b.category) IN ({marks})"
            " AND (b.exposure_type != 'safety_risk' OR COALESCE(b.confidence, 0) >= ?)"
            " ORDER BY b.posted_at DESC, b.id DESC",
            (org_id, *categories, SAFETY_HARD_CONFIDENCE),
        ).fetchall()
        for r in exposure_rows:
            if r["creator_id"] in hits or r["creator_id"] not in indexed_ids:
                continue
            if age_days(datetime.fromisoformat(r["posted_at"]), today) > SAFETY_WINDOW_DAYS:
                continue
            tag = matching_exclusion(r["category"], exclusions)
            if tag is not None:
                hits[r["creator_id"]] = ExcludedCreator(r["creator_id"], r["name"], tag, r["id"])

    pool = [r for r in indexed if r["id"] not in hits]
    activity = {r["id"]: recent_posts_per_week(conn, r["id"], today) for r in pool}
    best_er = max((r["comments_to_views"] or 0.0 for r in pool), default=0.0)
    best_ppw = max((p or 0.0 for p in activity.values()), default=0.0)
    candidates: list[Candidate] = []
    for r in pool:
        momentum = round(
            0.5 * _share(r["comments_to_views"], best_er)
            + 0.5 * _share(activity[r["id"]], best_ppw),
            4,
        )
        candidates.append(
            Candidate(
                creator_id=r["id"],
                name=r["name"],
                median_views_10=r["median_views_10"],
                default_cpm_eur=r["default_cpm_eur"],
                match_score=momentum,
                score_parts=ScoreParts(engagement_momentum=momentum),
            )
        )
    candidates.sort(key=lambda c: (-c.match_score, c.name.casefold(), c.creator_id))
    excluded = sorted(hits.values(), key=lambda e: (e.name.casefold(), e.creator_id))
    return MatchResult(candidates, excluded, not_indexed)


@dataclass(frozen=True)
class PricedCandidate:
    candidate: Candidate
    audit: CreatorAudit
    cpm_eur: float
    price_eur: float


@dataclass
class Tier1Pick:
    picked: list[PricedCandidate]
    blocked: list[PricedCandidate]  # hard_block, with their findings and evidence
    over_budget: list[PricedCandidate]
    total_eur: float  # offer_total of picked


def select_tier1(
    candidates: Sequence[Candidate],
    audits: Mapping[int, CreatorAudit],
    budget_eur: float,
    cfg: PricingConfig | None = None,
) -> Tier1Pick:
    """Greedy in rank order: a hard-blocked creator is set aside, anyone else is added while
    the offer total stays within budget; one who does not fit is skipped and the walk goes
    on. A candidate with no audit raises KeyError: never clean by default."""
    cfg = cfg or load_pricing()
    pick = Tier1Pick([], [], [], 0.0)
    for candidate in candidates:
        audit = audits[candidate.creator_id]
        cpm = creator_cpm(candidate.median_views_10, candidate.default_cpm_eur, cfg)
        priced = PricedCandidate(
            candidate, audit, cpm, creator_price(candidate.median_views_10, cpm)
        )
        if audit.severity == "hard_block":
            pick.blocked.append(priced)
            continue
        total = offer_total([*(p.price_eur for p in pick.picked), priced.price_eur])
        if total <= budget_eur:
            pick.picked.append(priced)
            pick.total_eur = total
        else:
            pick.over_budget.append(priced)
    return pick
