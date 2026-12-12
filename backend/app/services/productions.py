"""Productions: saving an uploaded script for the organization. Every read and write is scoped
to the organization."""

import json
import sqlite3
from datetime import UTC, datetime

from app.models.schemas import CastMemberInput, ProductionType


def create_production(
    conn: sqlite3.Connection,
    org_id: int,
    *,
    title: str,
    type: ProductionType,
    budget_eur: float,
    entity_id: int | None,
    cast: list[CastMemberInput],
    raw_text: str,
) -> int:
    """Saves the production and returns its ID. An entity or a cast creator outside the
    organization raises `ValueError` naming it, and nothing is saved."""
    if (
        entity_id is not None
        and not conn.execute(
            "SELECT 1 FROM entities WHERE id = ? AND org_id = ?", (entity_id, org_id)
        ).fetchone()
    ):
        raise ValueError(f"Unknown entity: {entity_id}")
    for member in cast:
        if not conn.execute(
            "SELECT 1 FROM creators WHERE id = ? AND org_id = ?", (member.creator_id, org_id)
        ).fetchone():
            raise ValueError(f"Unknown creator: {member.creator_id}")
    cur = conn.execute(
        "INSERT INTO productions (org_id, entity_id, title, type, budget_eur, cast_json,"
        " raw_text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            entity_id,
            title,
            type,
            budget_eur,
            json.dumps([m.model_dump() for m in cast], ensure_ascii=False),
            raw_text,
            datetime.now(UTC).isoformat(),
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid
