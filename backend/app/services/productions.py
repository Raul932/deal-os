"""Productions: saving an uploaded script for the organization, the details read from the
script (#116), the list of the organization's scripts with their analysis state, and editing
or removing one. Every read and write is scoped to the organization."""

import json
import math
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import PurePath

from pydantic import TypeAdapter

from app.models.schemas import (
    CastMember,
    CastMemberInput,
    CastSuggestion,
    Production,
    ProductionRun,
    ProductionSummary,
    ProductionType,
    ProductionUpdate,
    RunEvent,
    TypeSource,
)
from app.services import pricing
from app.services.orgs import fold
from app.services.scenes import HEADING_RE, split_by_headings

NEVER_RAN = "Not analyzed yet: run the analysis"
UNTITLED = "Untitled script"
TITLE_MAX_CHARS = 120
TITLE_MIN_LETTERS = 3
# Slot statuses sales holds: a production with one of them is never removed.
HELD = ("published", "reserved", "sold")

_CAST = TypeAdapter(list[CastMemberInput])
_EVENTS = TypeAdapter(list[RunEvent])
_IDS = TypeAdapter(list[int])


class ProductionHeld(Exception):
    """A slot of the production is published, reserved or sold: it can't be removed."""


# --- Details read from the script --------------------------------------------------------


def _title_from_file_name(filename: str | None) -> str:
    if not filename:
        return UNTITLED
    stem = PurePath(filename.replace("\\", "/")).name
    dot = stem.rfind(".")
    if dot > 0:
        stem = stem[:dot]
    title = " ".join(re.sub(r"[_-]+", " ", stem).split())
    return title or UNTITLED


def script_title(text: str, filename: str | None) -> str:
    """The script's first non-empty line when it reads as a title: at least 3 letters, at
    most 120 characters and not a scene heading; a line all in capitals becomes sentence
    case. Otherwise the file name without extension, `_` and `-` as spaces; with no file
    name, "Untitled script"."""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    letters = sum(1 for c in first if c.isalpha())
    if (
        letters >= TITLE_MIN_LETTERS
        and len(first) <= TITLE_MAX_CHARS
        and not HEADING_RE.match(first)
    ):
        return first[0] + first[1:].lower() if first.isupper() else first
    return _title_from_file_name(filename)


def initial_type(text: str) -> tuple[ProductionType, TypeSource]:
    """A screenplay (scene headings) is a film; an outline waits for the model's split."""
    if split_by_headings(text):
        return "film", "detected"
    return "youtube_show", "pending"


def default_entity_id(conn: sqlite3.Connection, org_id: int) -> int | None:
    """The organization's only production company, else None."""
    rows = conn.execute(
        "SELECT id FROM entities WHERE org_id = ? AND kind = 'production_company' LIMIT 2",
        (org_id,),
    ).fetchall()
    return rows[0]["id"] if len(rows) == 1 else None


# --- Create, read ------------------------------------------------------------------------


def _check_entity(conn: sqlite3.Connection, org_id: int, entity_id: int | None) -> None:
    if (
        entity_id is not None
        and not conn.execute(
            "SELECT 1 FROM entities WHERE id = ? AND org_id = ?", (entity_id, org_id)
        ).fetchone()
    ):
        raise ValueError(f"Unknown entity: {entity_id}")


def _check_cast(conn: sqlite3.Connection, org_id: int, cast: Sequence[CastMemberInput]) -> None:
    for member in cast:
        if not conn.execute(
            "SELECT 1 FROM creators WHERE id = ? AND org_id = ?", (member.creator_id, org_id)
        ).fetchone():
            raise ValueError(f"Unknown creator: {member.creator_id}")


def _check_budget(budget_eur: float | None) -> None:
    if budget_eur is not None and (not math.isfinite(budget_eur) or budget_eur <= 0):
        raise ValueError("budget_eur must be a number above 0")


def _cast_json(cast: Sequence[CastMemberInput]) -> str:
    return json.dumps([m.model_dump() for m in cast], ensure_ascii=False)


def create_production(
    conn: sqlite3.Connection,
    org_id: int,
    *,
    title: str,
    type: ProductionType,
    budget_eur: float | None,
    entity_id: int | None,
    cast: list[CastMemberInput],
    raw_text: str,
    type_source: TypeSource = "user",
    analyzing: bool = False,
) -> int:
    """Saves the production and returns its ID. An entity or a cast creator outside the
    organization raises `ValueError` naming it, and nothing is saved. No budget is stored as
    0 ("not set"). With `analyzing` the row starts as a run in progress (the upload starts
    one); otherwise it is `ready`, so a production analyzed outside the app is never left
    `analyzing`."""
    _check_entity(conn, org_id, entity_id)
    _check_cast(conn, org_id, cast)
    _check_budget(budget_eur)
    now = datetime.now(UTC).isoformat()
    cur = conn.execute(
        "INSERT INTO productions (org_id, entity_id, title, type, budget_eur, cast_json,"
        " raw_text, created_at, type_source, analysis_status, analysis_started_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            org_id,
            entity_id,
            title,
            type,
            budget_eur or 0,
            _cast_json(cast),
            raw_text,
            now,
            type_source,
            "analyzing" if analyzing else "ready",
            now if analyzing else None,
        ),
    )
    conn.commit()
    assert cur.lastrowid is not None
    return cur.lastrowid


def _row(conn: sqlite3.Connection, org_id: int, production_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT p.*, e.name AS entity_name FROM productions p"
        " LEFT JOIN entities e ON e.id = p.entity_id"
        " WHERE p.id = ? AND p.org_id = ?",
        (production_id, org_id),
    ).fetchone()
    return row


def run_state(row: sqlite3.Row) -> ProductionRun:
    """The run saved in the production's row. A `ready` row with no saved scenes was never
    analyzed: it reads as `failed` with `NEVER_RAN` (derived here, never stored)."""
    from app.graphs.production import STEPS  # graphs.production imports this module

    status = row["analysis_status"]
    error = row["analysis_error"]
    if status == "ready" and row["scenes_json"] is None:
        status, error = "failed", NEVER_RAN
    started = row["analysis_started_at"]
    return ProductionRun(
        status=status,
        step_names=list(STEPS),
        events=_EVENTS.validate_json(row["analysis_events_json"] or "[]"),
        error=error,
        started_at=datetime.fromisoformat(started) if started else None,
    )


def _production(conn: sqlite3.Connection, org_id: int, row: sqlite3.Row) -> Production:
    cast: list[CastMember] = []
    for member in _CAST.validate_json(row["cast_json"]):
        creator = conn.execute(
            "SELECT name, median_views_10 FROM creators WHERE id = ? AND org_id = ?",
            (member.creator_id, org_id),
        ).fetchone()
        name = creator["name"] if creator else f"Creator {member.creator_id}"
        views: int | None = creator["median_views_10"] if creator else None
        cast.append(
            CastMember(
                creator_id=member.creator_id,
                name=name,
                character=member.character,
                median_views_10=views,
                reach_uplift_percent=round((pricing.cast_reach_factor(views) - 1) * 100, 1),
            )
        )
    budget: float = row["budget_eur"]
    return Production(
        id=row["id"],
        title=row["title"],
        type=row["type"],
        type_source=row["type_source"],
        entity_id=row["entity_id"],
        entity_name=row["entity_name"],
        budget_eur=budget if budget > 0 else None,
        cast=cast,
        dismissed_cast=dismissed_cast(row),
        created_at=datetime.fromisoformat(row["created_at"]),
        run=run_state(row),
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


# --- The list ----------------------------------------------------------------------------


def _summary(conn: sqlite3.Connection, row: sqlite3.Row) -> ProductionSummary:
    from app.graphs.production import STEPS

    run = run_state(row)
    step: str | None = None
    if run.status != "ready" and run.events:
        step = run.events[-1].step
    slots = conn.execute(
        "SELECT status, value_eur FROM placement_slots"
        " WHERE production_id = ? AND is_internal = 0 AND status != 'rejected'",
        (row["id"],),
    ).fetchall()
    held = any(s["status"] in HELD for s in slots)
    return ProductionSummary(
        id=row["id"],
        title=row["title"],
        type=row["type"],
        type_source=row["type_source"],
        entity_name=row["entity_name"],
        created_at=datetime.fromisoformat(row["created_at"]),
        status=run.status,
        step=step,
        step_number=STEPS.index(step) + 1 if step in STEPS else None,
        step_count=len(STEPS),
        error=run.error,
        slot_count=len(slots),
        draft_slots=sum(1 for s in slots if s["status"] == "draft"),
        slots_value_eur=pricing.offer_total(s["value_eur"] for s in slots),
        removable=run.status != "analyzing" and not held,
    )


def list_productions(conn: sqlite3.Connection, org_id: int) -> list[ProductionSummary]:
    """The organization's scripts, newest first, with their analysis state and slots."""
    rows = conn.execute(
        "SELECT p.*, e.name AS entity_name FROM productions p"
        " LEFT JOIN entities e ON e.id = p.entity_id"
        " WHERE p.org_id = ? ORDER BY p.created_at DESC, p.id DESC",
        (org_id,),
    ).fetchall()
    return [_summary(conn, row) for row in rows]


# --- Update, delete ----------------------------------------------------------------------


def update_production(
    conn: sqlite3.Connection, org_id: int, production_id: int, update: ProductionUpdate
) -> bool:
    """Applies the fields that were sent (`model_fields_set`). Setting `type` also makes it
    the user's. A blank title, a budget that is not above 0, an unknown entity or cast
    creator raise `ValueError` and nothing changes. True when the stored type or cast
    changed, so the caller runs the analysis again. The production must be the org's."""
    row = _row(conn, org_id, production_id)
    if row is None:
        raise ValueError(f"Unknown production: {production_id}")
    sent = update.model_fields_set
    sets: dict[str, object] = {}
    changed = False
    if "title" in sent:
        title = (update.title or "").strip()
        if not title:
            raise ValueError("The title can't be blank")
        sets["title"] = title
    if "type" in sent:
        if update.type is None:
            raise ValueError("type can't be null")
        sets["type"] = update.type
        sets["type_source"] = "user"
        changed = changed or update.type != row["type"]
    if "entity_id" in sent:
        _check_entity(conn, org_id, update.entity_id)
        sets["entity_id"] = update.entity_id
    if "budget_eur" in sent:
        _check_budget(update.budget_eur)
        sets["budget_eur"] = update.budget_eur or 0
    if "cast" in sent:
        cast = update.cast or []
        _check_cast(conn, org_id, cast)
        before = [m.model_dump() for m in _CAST.validate_json(row["cast_json"])]
        sets["cast_json"] = _cast_json(cast)
        changed = changed or [m.model_dump() for m in cast] != before
    if "dismissed_cast" in sent:
        sets["cast_dismissed_json"] = json.dumps(sorted(set(update.dismissed_cast or [])))
    if sets:
        columns = ", ".join(f"{name} = ?" for name in sets)
        conn.execute(
            f"UPDATE productions SET {columns} WHERE id = ? AND org_id = ?",
            (*sets.values(), production_id, org_id),
        )
        conn.commit()
    return changed


def delete_production(conn: sqlite3.Connection, org_id: int, production_id: int) -> None:
    """Deletes the production and its slots. `ProductionHeld` when a slot is published,
    reserved or sold; nothing is deleted then. Unknown productions are ignored."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            "SELECT 1 FROM productions WHERE id = ? AND org_id = ?", (production_id, org_id)
        ).fetchone():
            return
        marks = ", ".join("?" * len(HELD))
        if conn.execute(
            f"SELECT 1 FROM placement_slots WHERE production_id = ? AND status IN ({marks})",
            (production_id, *HELD),
        ).fetchone():
            raise ProductionHeld("A slot of this script is published, reserved or sold")
        conn.execute("DELETE FROM placement_slots WHERE production_id = ?", (production_id,))
        conn.execute("DELETE FROM productions WHERE id = ? AND org_id = ?", (production_id, org_id))


# --- Cast suggestions --------------------------------------------------------------------


def dismissed_cast(row: sqlite3.Row) -> list[int]:
    return _IDS.validate_json(row["cast_dismissed_json"] or "[]")


def cast_suggestions(
    conn: sqlite3.Connection, org_id: int, row: sqlite3.Row, characters: Sequence[str]
) -> list[CastSuggestion]:
    """Roster creators of the organization whose name, case and accents folded, is in the
    script between non-letter boundaries; never one already cast or dismissed. A creator
    whose folded name is a character's carries that character. By name."""
    from app.graphs.production import character_key  # graphs.production imports this module

    text = fold(row["raw_text"] or "")
    taken = {m.creator_id for m in _CAST.validate_json(row["cast_json"])}
    taken |= set(dismissed_cast(row))
    by_key = {character_key(c): c for c in characters}
    found: list[CastSuggestion] = []
    for creator in conn.execute(
        "SELECT id, name FROM creators WHERE org_id = ? AND is_roster = 1 ORDER BY name, id",
        (org_id,),
    ):
        if creator["id"] in taken:
            continue
        name = fold(creator["name"])
        if not name or not re.search(rf"(?<![^\W\d_]){re.escape(name)}(?![^\W\d_])", text):
            continue
        found.append(
            CastSuggestion(
                creator_id=creator["id"], name=creator["name"], character=by_key.get(name)
            )
        )
    return found


def production_row(conn: sqlite3.Connection, org_id: int, production_id: int) -> sqlite3.Row | None:
    """The production's row, entity name joined; None for another organization's."""
    return _row(conn, org_id, production_id)
