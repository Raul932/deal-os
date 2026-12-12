"""Productions: saving an uploaded script for the organization. Every read and write is scoped
to the organization."""

import json
import sqlite3
from datetime import UTC, datetime

from pydantic import TypeAdapter

from app.models.schemas import CastMember, CastMemberInput, Production, ProductionType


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


_CAST = TypeAdapter(list[CastMemberInput])


def _row(conn: sqlite3.Connection, org_id: int, production_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT p.*, e.name AS entity_name FROM productions p"
        " LEFT JOIN entities e ON e.id = p.entity_id"
        " WHERE p.id = ? AND p.org_id = ?",
        (production_id, org_id),
    ).fetchone()
    return row


def _production(conn: sqlite3.Connection, org_id: int, row: sqlite3.Row) -> Production:
    cast: list[CastMember] = []
    for member in _CAST.validate_json(row["cast_json"]):
        creator = conn.execute(
            "SELECT name FROM creators WHERE id = ? AND org_id = ?", (member.creator_id, org_id)
        ).fetchone()
        name = creator["name"] if creator else f"Creator {member.creator_id}"
        cast.append(CastMember(creator_id=member.creator_id, name=name, character=member.character))
    return Production(
        id=row["id"],
        title=row["title"],
        type=row["type"],
        entity_id=row["entity_id"],
        entity_name=row["entity_name"],
        budget_eur=row["budget_eur"],
        cast=cast,
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def get_production(conn: sqlite3.Connection, org_id: int, production_id: int) -> Production | None:
    """The organization's production with its entity name and cast names; None when it is
    unknown or belongs to another organization."""
    row = _row(conn, org_id, production_id)
    return _production(conn, org_id, row) if row else None


def production_raw(
    conn: sqlite3.Connection, org_id: int, production_id: int
) -> tuple[Production, str, list[CastMemberInput]] | None:
    """The production, its script text and its cast, for the analysis; None as in
    `get_production`."""
    row = _row(conn, org_id, production_id)
    if row is None:
        return None
    return (
        _production(conn, org_id, row),
        row["raw_text"] or "",
        _CAST.validate_json(row["cast_json"]),
    )
