"""A creator's content profile (#131): two or three sentences on what they make, for whom and in
what tone, written by the fast model from their newest posts. Stored on the creator, shown on
the creator page and read by the brand-fit judge of every brief run. Built at indexing and by
`scripts.content_profiles` for creators indexed before it existed."""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, cast

from pydantic import BaseModel, StringConstraints

from app.services.creators import parse_audience
from app.services.llm import ModelClient, call_llm

PROFILE_POSTS = 50
CAPTION_CHARS = 200
# The fast tier shares one key and one daily quota with brief parsing and tone fit (20 requests a
# day per model on the free tier). A run of profile calls therefore stops after this many, and at
# the first 429, so the Deal Room can still parse briefs the same day.
PROFILE_CALLS_PER_RUN = 10


@dataclass
class ProfileBudget:
    """How many profile calls one indexing run or script run may still make. `stop` is set at the
    first quota error: no further call is made."""

    cap: int = PROFILE_CALLS_PER_RUN
    used: int = 0
    quota_out: bool = False

    @property
    def open(self) -> bool:
        return not self.quota_out and self.used < self.cap

    def spend(self) -> None:
        self.used += 1

    def stop(self) -> None:
        self.quota_out = True


class ContentProfile(BaseModel):
    """LLM schema: the creator's content in two or three sentences."""

    summary: Annotated[str, StringConstraints(min_length=20, max_length=500)]


@dataclass(frozen=True)
class FitInput:
    """What the brand-fit judge reads about one creator."""

    name: str
    content_profile: str | None
    tone_summary: str | None
    paid_categories: dict[str, int]  # category → distinct paid posts in it
    top_age_band: str | None  # the creator's largest audience age band


def _hashtags(raw: str | None) -> list[str]:
    try:
        tags = json.loads(raw or "[]")
    except ValueError:
        return []
    return [str(t) for t in cast(list[object], tags)] if isinstance(tags, list) else []


def _posts(conn: sqlite3.Connection, creator_id: int) -> list[dict[str, object]]:
    rows = conn.execute(
        "SELECT platform, title, caption, hashtags_json FROM content_items WHERE creator_id = ?"
        " ORDER BY posted_at IS NULL, posted_at DESC, id DESC LIMIT ?",
        (creator_id, PROFILE_POSTS),
    ).fetchall()
    return [
        {
            "platform": r["platform"],
            "title": r["title"],
            "caption": (r["caption"] or "")[:CAPTION_CHARS] or None,
            "hashtags": _hashtags(r["hashtags_json"]),
        }
        for r in rows
    ]


def build_content_profile(
    conn: sqlite3.Connection,
    creator_id: int,
    *,
    client: ModelClient | None = None,
    refresh: bool = False,
) -> str | None:
    """Writes the creator's content profile from their newest `PROFILE_POSTS` posts (and tone
    summary, when set) with one fast-tier call, stores it and returns it. `None`, with no call
    and nothing stored, when the creator has no posts. A model failure raises `LlmError`."""
    posts = _posts(conn, creator_id)
    if not posts:
        return None
    row = conn.execute(
        "SELECT name, tone_summary FROM creators WHERE id = ?", (creator_id,)
    ).fetchone()
    user = json.dumps(
        {"creator": row["name"], "tone_summary": row["tone_summary"], "posts": posts},
        ensure_ascii=False,
        indent=1,
    )
    answer = call_llm("content_profile", user, ContentProfile, client=client, refresh=refresh)
    summary = " ".join(answer.summary.split())
    conn.execute("UPDATE creators SET content_profile = ? WHERE id = ?", (summary, creator_id))
    conn.commit()
    return summary


def _paid_categories(conn: sqlite3.Connection, creator_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT category, COUNT(DISTINCT COALESCE(content_item_id, -id)) FROM brand_exposures"
        " WHERE creator_id = ? AND exposure_type = 'paid_ad' GROUP BY category ORDER BY category",
        (creator_id,),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def _top_age_band(row: sqlite3.Row) -> str | None:
    audience = parse_audience(row["verified_audience_json"], "verified") or parse_audience(
        row["estimated_audience_json"], "estimated"
    )
    if audience is None or not audience.age_band_shares:
        return None
    shares = audience.age_band_shares
    return max(shares, key=lambda band: shares[band])


def profile_inputs(
    conn: sqlite3.Connection, org_id: int, ids: Sequence[int]
) -> dict[int, FitInput]:
    """The brand-fit inputs of the org's given creators; other orgs' creators are left out."""
    if not ids:
        return {}
    marks = ", ".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT id, name, content_profile, tone_summary, verified_audience_json,"
        f" estimated_audience_json FROM creators WHERE org_id = ? AND id IN ({marks})",
        (org_id, *ids),
    ).fetchall()
    return {
        r["id"]: FitInput(
            name=r["name"],
            content_profile=r["content_profile"] or None,
            tone_summary=r["tone_summary"] or None,
            paid_categories=_paid_categories(conn, r["id"]),
            top_age_band=_top_age_band(r),
        )
        for r in rows
    }
