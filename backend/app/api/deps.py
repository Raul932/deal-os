"""Request dependencies: the database connection, the organization in `X-Org-Id`, the LLM
client, the clients a creator's indexing and the Live URL Analyzer need, and the Google OAuth
client."""

import os
import sqlite3
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Annotated

import httpx2
from fastapi import Depends, Header, HTTPException, UploadFile

from app.config import load_env
from app.graphs.url_analysis import AnalyzeDeps
from app.models.db import connect
from app.models.schemas import Organization
from app.services import images
from app.services.cache import CacheMissError, demo_mode
from app.services.google_oauth import OAuthConfig, oauth_config
from app.services.indexing import IndexDeps
from app.services.ledger import AudioDeps, default_audio_deps
from app.services.llm import (
    LlmConfigError,
    LlmError,
    ModelClient,
    client_for,
    vision_client_for,
)
from app.services.media import run_analyzer_tool
from app.services.orgs import YouTubeKeyMissingError, get_org
from app.services.proof import ProofDeps
from app.services.tiktok_apify import ANALYZER_TIMEOUT_S
from app.services.transcripts import TranscriptSources, download_audio, youtube_captions
from app.services.youtube import YouTubeClient, YouTubeError


def get_db() -> Iterator[sqlite3.Connection]:
    """One connection per request, closed afterwards."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]


def current_org(x_org_id: Annotated[int | None, Header()] = None, *, conn: Db) -> Organization:
    """The organization every scoped route works in. Missing header → 400, unknown → 404;
    a header that is not a number fails validation (422)."""
    if x_org_id is None:
        raise HTTPException(400, "X-Org-Id header is required")
    org = get_org(conn, x_org_id)
    if org is None:
        raise HTTPException(404, f"Unknown organization: {x_org_id}")
    return org


CurrentOrg = Annotated[Organization, Depends(current_org)]


def fast_llm() -> ModelClient:
    """The fast-tier client. Never raises: a missing key surfaces when it is used."""
    return client_for("fast")


def strong_llm() -> ModelClient:
    """The strong-tier client (Claude). Never raises: a missing key surfaces when it is used."""
    return client_for("strong")


def image_gen() -> images.ImageClient:
    """The image client. Never raises: a missing key surfaces when it is used."""
    return images.image_client()


def csv_text(file: UploadFile) -> str:
    """An uploaded CSV as text, a leading BOM dropped. 422 if it is not UTF-8."""
    try:
        return file.file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "The file is not UTF-8 CSV") from None


DEMO_MISS = "This request is not cached in demo mode: re-warm the cache or turn DEMO_MODE off"


def index_deps() -> IndexDeps:
    """The YouTube client (None without `YOUTUBE_API_KEY`), the Apify token and the
    Influencers.club key, from `.env`."""
    load_env()
    key = os.environ.get("YOUTUBE_API_KEY") or None
    return IndexDeps(
        youtube=YouTubeClient(key) if key else None,
        tiktok_token=os.environ.get("APIFY_TOKEN") or None,
        influencers_club_key=os.environ.get("INFLUENCERS_CLUB_API_KEY") or None,
    )


_analyze_http = httpx2.Client(timeout=ANALYZER_TIMEOUT_S)


def analyze_deps() -> AnalyzeDeps:
    """The Live URL Analyzer's clients from `.env`: YouTube (None without `YOUTUBE_API_KEY`),
    the Apify token, captions (no Whisper), the fast-tier model for Layer 2 and the vision
    model for Layer 3."""
    load_env()
    key = os.environ.get("YOUTUBE_API_KEY") or None
    return AnalyzeDeps(
        youtube=YouTubeClient(key) if key else None,
        tiktok_token=os.environ.get("APIFY_TOKEN") or None,
        audio=replace(default_audio_deps(), client=client_for("fast")),
        vision=vision_client_for("fast"),
        run=run_analyzer_tool,
        http=_analyze_http,
        ad_client=client_for("fast", thinking_level="low"),  # whole post: low thinking
    )


_track_http = httpx2.Client(timeout=120)


def track_deps() -> TranscriptSources:
    """Where a catalog track's words come from (#141): YouTube captions, else Groq Whisper on
    the downloaded audio when `GROQ_API_KEY` is set."""
    load_env()
    return TranscriptSources(
        fetcher=youtube_captions,
        downloader=download_audio,
        http=_track_http,
        groq_key=os.environ.get("GROQ_API_KEY") or None,
    )


def proof_deps() -> ProofDeps:
    """The proof run's clients from `.env` (#131): YouTube with `refresh=True` (the post's
    figures are read now, never from the cache; in DEMO_MODE the cache is all there is), the
    Apify token, captions only (no Whisper, no vector store) and the fast-tier model for the
    message and comment checks."""
    load_env()
    key = os.environ.get("YOUTUBE_API_KEY") or None
    return ProofDeps(
        youtube=YouTubeClient(key, refresh=not demo_mode()) if key else None,
        tiktok_token=os.environ.get("APIFY_TOKEN") or None,
        http=_analyze_http,
        audio=AudioDeps(sources=track_deps(), collection=None),
        llm=client_for("fast"),
    )


@dataclass
class GoogleDeps:
    """The OAuth client (None when `.env` does not configure it) and the HTTP client for
    Google's token, Data and Analytics endpoints."""

    config: OAuthConfig | None
    http: httpx2.Client


_google_http = httpx2.Client(timeout=30)


def google_deps() -> GoogleDeps:
    return GoogleDeps(oauth_config(), _google_http)


@contextmanager
def youtube_http_errors() -> Generator[None]:
    """Turns YouTube failures into HTTP errors: a missing key or a demo-mode cache miss → 503,
    a failed Data API request → 502."""
    try:
        yield
    except CacheMissError:
        raise HTTPException(503, DEMO_MISS) from None
    except YouTubeKeyMissingError as error:
        raise HTTPException(503, str(error)) from None
    except YouTubeError as error:
        raise HTTPException(502, str(error)) from None


@contextmanager
def llm_http_errors() -> Generator[None]:
    """Turns LLM failures into HTTP errors: a demo-mode cache miss or a missing key → 503,
    any other LLM error → 502, each with a readable `detail`."""
    try:
        yield
    except CacheMissError:
        raise HTTPException(503, DEMO_MISS) from None
    except LlmConfigError as error:
        raise HTTPException(503, str(error)) from None
    except LlmError as error:
        raise HTTPException(502, str(error)) from None
