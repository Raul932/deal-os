"""Live analysis of one post URL: a YouTube or TikTok video, streamed step by step."""

import logging
import threading
import time
from collections.abc import AsyncIterator
from contextlib import closing
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse

from app.api import creators as creators_api
from app.api.deps import CurrentOrg, Db, analyze_deps, fast_llm, llm_http_errors
from app.graphs.url_analysis import TIKTOK_RUN_TIMEOUT_S, AnalyzeDeps, run_url_analysis
from app.models.db import connect
from app.models.schemas import AnalyzeUrlEvent, AnalyzeUrlRequest, Opportunity
from app.services.analyzer_opportunities import Refused, turn_into_opportunities
from app.services.llm import ModelClient
from app.services.post_url import PostUrl, UnsupportedUrlError, parse_post_url
from app.services.url_analysis import load_analysis

router = APIRouter(tags=["analyze_url"])
log = logging.getLogger("app.analyze_url")


def post_url(body: AnalyzeUrlRequest) -> PostUrl:
    """The pasted link, checked before any stream starts: anything but one YouTube or TikTok
    video is a 422 with a message."""
    try:
        return parse_post_url(body.url)
    except UnsupportedUrlError as error:
        raise HTTPException(422, str(error)) from None


BUSY_MESSAGE = "An analysis is already running for this organization. Wait for it to finish."
running: dict[int, float] = {}
_running_lock = threading.Lock()


def analysis_slot(org: CurrentOrg, _valid: Annotated[PostUrl, Depends(post_url)]) -> int:
    """One live analysis at a time per organization: each one is a paid Apify run, yt-dlp,
    ffmpeg and model calls. A second one is a 429 before any stream starts. A slot older than
    the longest run is stale (its stream never started) and is taken over. It depends on the
    parsed link, so a rejected link never takes a slot."""
    now = time.monotonic()
    with _running_lock:
        started = running.get(org.id)
        if started is not None and now - started < TIKTOK_RUN_TIMEOUT_S + 30:
            raise HTTPException(429, BUSY_MESSAGE)
        running[org.id] = now
    return org.id


@router.post("/analyze-url", response_class=EventSourceResponse)
async def analyze_url(
    org: CurrentOrg,
    target: Annotated[PostUrl, Depends(post_url)],
    request: Request,
    deps: Annotated[AnalyzeDeps, Depends(analyze_deps)],
    slot: Annotated[int, Depends(analysis_slot)],
) -> AsyncIterator[AnalyzeUrlEvent]:
    """SSE: one event per step. There is no GET for the result, so the `save_analysis` `done`
    event carries it in `result` (and its id in `result_id`). An `error` event ends the run."""
    started = time.perf_counter()
    try:
        async for event in run_url_analysis(org.id, target, deps, str(request.base_url)):
            out = AnalyzeUrlEvent.model_validate(event.model_dump())
            if event.step == "save_analysis" and event.status == "done" and event.result_id:
                with closing(connect()) as conn:
                    out.result = load_analysis(conn, event.result_id)
            yield out
    finally:
        with _running_lock:
            running.pop(slot, None)
        seconds = time.perf_counter() - started
        log.info(
            "analyze-url %s %s %.2f s", target.platform, target.video_id or target.url, seconds
        )


@router.post("/analyze-url/{analysis_id}/opportunities", response_model=list[Opportunity])
def analysis_opportunities(
    analysis_id: int,
    org: CurrentOrg,
    conn: Db,
    llm: Annotated[ModelClient, Depends(fast_llm)],
) -> list[Opportunity]:
    """Turns an analyzed ad into Radar opportunities (#199): the poster becomes a watchlist
    creator, the post goes into the ledger, and Radar's own steps make the campaigns that hold
    it. Returns their opportunities, best score first; the rest of the feed is unchanged. 404
    for another org's analysis, 409 when the post cannot be a Radar campaign."""
    try:
        with llm_http_errors():
            return turn_into_opportunities(conn, org.id, analysis_id, creators_api.today(), llm)
    except LookupError as error:
        raise HTTPException(404, str(error)) from None
    except Refused as error:
        raise HTTPException(409, str(error)) from None
