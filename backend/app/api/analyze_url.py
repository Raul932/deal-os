"""Live analysis of one post URL: a YouTube or TikTok video, streamed step by step."""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import closing
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse

from app.api.deps import CurrentOrg, analyze_deps
from app.graphs.url_analysis import AnalyzeDeps, run_url_analysis
from app.models.db import connect
from app.models.schemas import AnalyzeUrlEvent, AnalyzeUrlRequest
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


@router.post("/analyze-url", response_class=EventSourceResponse)
async def analyze_url(
    org: CurrentOrg,
    target: Annotated[PostUrl, Depends(post_url)],
    request: Request,
    deps: Annotated[AnalyzeDeps, Depends(analyze_deps)],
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
        seconds = time.perf_counter() - started
        log.info(
            "analyze-url %s %s %.2f s", target.platform, target.video_id or target.url, seconds
        )
