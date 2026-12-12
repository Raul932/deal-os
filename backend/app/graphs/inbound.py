"""Inbound Deal Room nodes: a pasted brief becomes a `ParsedBrief`, and the brand's competitors
come from the org's catalog. Plain functions for now; #11 wires them into LangGraph."""

import sqlite3

from app.models.schemas import CompetitorExpansion, ParsedBrief
from app.services.llm import ModelClient, call_llm
from app.services.orgs import catalog_categories, find_sponsor


def parse_brief(
    conn: sqlite3.Connection, org_id: int, text: str, *, client: ModelClient | None = None
) -> ParsedBrief:
    """Parses brief text with the fast tier. A brand found in the catalog takes the catalog's
    spelling and category; otherwise a category outside the catalog becomes null."""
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
    return brief.model_copy(
        update={
            "brand": brand,
            "category": category,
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
