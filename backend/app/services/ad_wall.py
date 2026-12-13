"""Ads this week (#165): every outside creator's paid post and story of the last 7 days,
newest first, with the current campaign that holds it and whether its brand has a contact."""

import json
import sqlite3
from datetime import date, datetime, tzinfo
from zoneinfo import ZoneInfo

from app.models.schemas import AdWallItem
from app.services.brand_contacts import contact_checker
from app.services.creators import EXPOSURE_SELECT, exposure_from_row, local_day

AD_WALL_DAYS = 7
"""Today and the 6 days before it, by posting day in `WALL_TZ`."""

WALL_TZ = ZoneInfo("Europe/Bucharest")
"""The zone of a posting day: the rep's, not the server's."""


def _moment(value: str, tz: tzinfo) -> datetime:
    """`posted_at` as an aware time; a value without a zone is local, as in `local_day`."""
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=tz)


def _campaign_of(conn: sqlite3.Connection, org_id: int) -> dict[int, int]:
    """Ledger row id to the id of the org's current campaign that holds it."""
    found: dict[int, int] = {}
    rows = conn.execute(
        "SELECT id, exposure_ids_json FROM campaigns WHERE org_id = ? AND is_current = 1"
        " ORDER BY id",
        (org_id,),
    )
    for row in rows:
        for exposure_id in json.loads(row["exposure_ids_json"]):
            found.setdefault(int(exposure_id), row["id"])
    return found


def list_ad_wall(
    conn: sqlite3.Connection,
    org_id: int,
    today: date,
    media_base: str,
    tz: tzinfo = WALL_TZ,
) -> list[AdWallItem]:
    """The org's outside creators' `paid_ad` rows posted today or in the 6 days before (days
    in `tz`, Europe/Bucharest by default; `today` is injectable), newest first.
    `media_base` is the app's base URL, ending in `/`."""
    rows = conn.execute(
        EXPOSURE_SELECT + " WHERE c.org_id = ? AND c.is_roster = 0 AND b.exposure_type = 'paid_ad'",
        (org_id,),
    ).fetchall()
    # posted_at mixes "...000Z", "+00:00" and "Z": compare parsed values, never the strings.
    recent = [r for r in rows if 0 <= (today - local_day(r["posted_at"], tz)).days < AD_WALL_DAYS]
    recent.sort(key=lambda r: (_moment(r["posted_at"], tz), r["id"]), reverse=True)
    campaigns = _campaign_of(conn, org_id)
    has_contact = contact_checker(conn, org_id)
    items: list[AdWallItem] = []
    for r in recent:
        items.append(
            AdWallItem(
                exposure=exposure_from_row(r, media_base),
                campaign_id=campaigns.get(r["id"]),
                brand_has_contact=has_contact(r["brand"]),
            )
        )
    return items
