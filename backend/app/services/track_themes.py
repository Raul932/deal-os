"""Reading a catalog track (#141): what the song is about and which sponsor categories it
suits. The lyrics come from the linked video's captions, else Groq Whisper when a key is set;
without either the model reads the title and the artist only. One fast-tier call returns a
one-sentence theme and up to five categories from the shared list, each with a reason. Tier 2
then offers the track to a brief in one of those categories (`internal_assets.offered_tracks`)."""

import json
import sqlite3
from collections.abc import Callable

from pydantic import BaseModel, Field

from app.config import load_categories
from app.services.cache import CacheMissError
from app.services.llm import ModelClient, call_llm
from app.services.own_assets import AssetInvalid, AssetRow, get_asset
from app.services.transcripts import (
    TranscriptBlockedError,
    TranscriptSources,
    WhisperError,
    fetch_captions,
    whisper_transcript,
)

LYRICS_LIMIT = 6000  # characters of lyrics sent to the model
MAX_CATEGORIES = 5


class TrackCategory(BaseModel):
    """LLM schema: one category the song suits, and why."""

    category: str
    reason: str = Field(min_length=1)


class TrackTheme(BaseModel):
    """LLM schema: the song's theme and the categories it suits."""

    theme: str = Field(min_length=1)
    categories: list[TrackCategory] = Field(max_length=MAX_CATEGORIES)


def lyrics_for(video_id: str, sources: TranscriptSources) -> str | None:
    """The video's words: its captions, else Whisper when `sources.groq_key` is set, else None.
    Never raises: a blocked request, a Whisper failure or a demo-mode cache miss is None."""
    try:
        transcript = fetch_captions(video_id, fetcher=sources.fetcher)
        if transcript is None and sources.groq_key:
            transcript = whisper_transcript(
                video_id,
                api_key=sources.groq_key,
                http=sources.http,
                downloader=sources.downloader,
            )
    except (TranscriptBlockedError, WhisperError, CacheMissError):
        return None
    if transcript is None:
        return None
    text = " ".join(" ".join(line.text for line in transcript.lines).split())
    return text or None


def check_theme(known: tuple[str, ...]) -> Callable[[TrackTheme], None]:
    """Rejects a category outside the shared list or one listed twice. Passed to `call_llm`
    as `check`, so a wrong answer is retried once and never cached."""
    allowed = set(known)

    def check(answer: TrackTheme) -> None:
        seen: set[str] = set()
        for item in answer.categories:
            if item.category not in allowed:
                raise ValueError(f"{item.category!r} is not in `categories`: use those names only")
            if item.category in seen:
                raise ValueError(f"{item.category!r} is listed twice: list a category once")
            seen.add(item.category)

    return check


def read_track(
    conn: sqlite3.Connection,
    org_id: int,
    asset_id: int,
    *,
    client: ModelClient | None,
    sources: TranscriptSources,
) -> AssetRow | None:
    """Reads the track and saves its theme, categories, their reasons and where they come from
    ("lyrics" when the song's words were found, else "title"). Categories a person set (source
    "user") are kept: only the theme is refreshed. None outside the organization;
    `AssetInvalid` for an event. A model failure raises an `LlmError` and changes nothing."""
    asset = get_asset(conn, org_id, asset_id)
    if asset is None:
        return None
    if asset.kind != "music_sync":
        raise AssetInvalid("Only a catalog track can be read")
    video = (
        conn.execute(
            "SELECT ci.external_id, ci.title, c.name FROM content_items ci"
            " JOIN creators c ON c.id = ci.creator_id WHERE ci.id = ?",
            (asset.content_item_id,),
        ).fetchone()
        if asset.content_item_id is not None
        else None
    )
    lyrics = lyrics_for(video["external_id"], sources) if video is not None else None
    categories = load_categories()
    user = json.dumps(
        {
            "title": (video["title"] if video is not None else None) or asset.name,
            "artist": video["name"] if video is not None else None,
            "lyrics": lyrics[:LYRICS_LIMIT] if lyrics else None,
            "categories": list(categories),
        },
        ensure_ascii=False,
    )
    answer = call_llm("track_theme", user, TrackTheme, client=client, check=check_theme(categories))
    if asset.categories_source == "user":
        # A person set these categories by hand: a re-read only refreshes the theme.
        with conn:
            conn.execute(
                "UPDATE own_assets SET theme = ? WHERE id = ? AND org_id = ?",
                (answer.theme.strip(), asset_id, org_id),
            )
        return get_asset(conn, org_id, asset_id)
    reasons = {item.category: item.reason.strip() for item in answer.categories}
    with conn:
        conn.execute(
            "UPDATE own_assets SET theme = ?, categories_json = ?, category_reasons_json = ?,"
            " categories_source = ? WHERE id = ? AND org_id = ?",
            (
                answer.theme.strip(),
                json.dumps(list(reasons)),
                json.dumps(reasons, ensure_ascii=False),
                "lyrics" if lyrics else "title",
                asset_id,
                org_id,
            ),
        )
    return get_asset(conn, org_id, asset_id)
