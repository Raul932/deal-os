"""The Live URL Analyzer run: one pasted post, its evidence streamed step by step. A YouTube
video gets metadata and transcript (in parallel), Layer 1 and Layer 2; a TikTok post gets a
single-post Apify run, Layer 1, a contact sheet and Layer 3. Every detection function is the
one ingestion uses. `save_analysis` writes the ledger only for a roster creator of the org."""

import threading
from collections.abc import AsyncIterator
from contextlib import closing
from dataclasses import dataclass
from typing import Any, TypedDict

import httpx2
from langgraph.graph import END, START, StateGraph  # pyright: ignore[reportMissingTypeStubs]
from langgraph.graph.state import (  # pyright: ignore[reportMissingTypeStubs]
    CompiledStateGraph,
)

from app.graphs.events import Update, step, stream_events
from app.models.db import connect
from app.models.schemas import RunEvent
from app.services.contact_sheet import ContactSheet
from app.services.content import IngestedPost
from app.services.detection import (
    AudioHit,
    Brand,
    Detection,
    DisclosureTerm,
    VisualFinding,
    VisualResult,
    audio_hits,
    detect_post,
    load_brand_terms,
    load_disclosure_terms,
    load_visual_overrides,
    org_brands,
    post_text,
    shown_visual,
)
from app.services.ledger import AudioDeps, find_visual, sheet_for
from app.services.llm import VisionClient
from app.services.media import Runner
from app.services.post_url import PostUrl
from app.services.tiktok_apify import fetch_post
from app.services.transcripts import Chunk, Transcript, chunk_transcript, get_transcript
from app.services.url_analysis import (
    Findings,
    find_roster_creator,
    save_analysis,
    write_roster_post,
)
from app.services.youtube import YouTubeClient

YOUTUBE_RUN_TIMEOUT_S = 30
TIKTOK_RUN_TIMEOUT_S = 360


@dataclass(frozen=True)
class AnalyzeDeps:
    youtube: YouTubeClient | None
    tiktok_token: str | None
    audio: AudioDeps
    vision: VisionClient | None
    run: Runner
    http: httpx2.Client | None


class AnalyzeState(TypedDict):
    """Starts with `cancelled`, `org_id`, `target`, `deps`, `media_base`; each step adds its
    own keys."""

    cancelled: threading.Event
    org_id: int
    target: PostUrl
    deps: AnalyzeDeps
    media_base: str
    post: IngestedPost
    channel_id: str | None
    handle: str | None
    transcript: Transcript | None
    chunks: list[Chunk]
    transcript_why: str
    brands: list[Brand]
    disclosures: list[DisclosureTerm]
    text: list[Detection]
    audio: list[AudioHit]
    sheet: ContactSheet
    visual: VisualResult
    visual_findings: list[VisualFinding]
    analysis_id: int
    on_roster: bool


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# --- fetch ---------------------------------------------------------------------------------


def _youtube_meta(state: AnalyzeState) -> Update:
    client = state["deps"].youtube
    if client is None:
        raise RuntimeError("YOUTUBE_API_KEY is not set")
    video_id = state["target"].video_id
    assert video_id is not None  # parse_post_url always sets it for YouTube
    meta = client.video(video_id)
    if meta is None:
        raise RuntimeError("Video not found or private")
    return {"post": meta.post, "channel_id": meta.channel_id}


def _tiktok_meta(state: AnalyzeState) -> Update:
    deps = state["deps"]
    found = fetch_post(state["target"].url, deps.tiktok_token, deps.http)
    if found is None:
        raise RuntimeError("TikTok post not found or private")
    return {"post": found.post, "handle": found.handle}


def _meta_detail(state: AnalyzeState, update: Update) -> str:
    post: IngestedPost = update["post"]
    return post.title or post.caption or post.external_id


def _transcript(state: AnalyzeState) -> Update:
    video_id = state["target"].video_id
    assert video_id is not None
    outcome = get_transcript(video_id, demo=False, sources=state["deps"].audio.sources)
    if outcome.transcript is None:
        reason = outcome.status.replace("_", " ")
        note = f" ({outcome.note})" if outcome.note else ""
        return {"transcript": None, "chunks": [], "transcript_why": f"{reason}{note}"}
    return {"transcript": outcome.transcript, "chunks": chunk_transcript(outcome.transcript.lines)}


def _transcript_detail(state: AnalyzeState, update: Update) -> str:
    if update["transcript"] is None:
        return f"No transcript: {update['transcript_why']}"
    return f"{_plural(len(update['chunks']), 'piece')} of 30 s"


# --- detect --------------------------------------------------------------------------------


def _text(state: AnalyzeState) -> Update:
    with closing(connect()) as conn:
        brands = org_brands(conn, state["org_id"], load_brand_terms())
    disclosures = load_disclosure_terms()
    post = state["post"]
    text = post_text(post.title, post.caption, post.hashtags)
    found = detect_post(text, post.is_sponsored, brands, disclosures)
    return {"brands": brands, "disclosures": disclosures, "text": found}


def _text_detail(state: AnalyzeState, update: Update) -> str:
    found: list[Detection] = update["text"]
    if not found:
        return "No paid brand in the text"
    return "Paid in the text: " + ", ".join(d.brand for d in found)


def _audio(state: AnalyzeState) -> Update:
    hits, _ = audio_hits(
        state["post"].title,
        state.get("chunks", []),
        state["brands"],
        client=state["deps"].audio.client,
    )
    return {"audio": hits}


def _audio_detail(state: AnalyzeState, update: Update) -> str:
    hits: list[AudioHit] = update["audio"]
    if not hits:
        return "No brand said in the video"
    return "Said: " + ", ".join(f"{h.brand} at {h.timestamp_sec} s" for h in hits)


def _sheet(state: AnalyzeState) -> Update:
    post = state["post"]
    sheet = sheet_for(post.external_id, post.url, state["deps"].run)
    if isinstance(sheet, str):
        raise RuntimeError(f"No contact sheet: {sheet}")
    return {"sheet": sheet}


def _visual(state: AnalyzeState) -> Update:
    post = state["post"]
    overrides = load_visual_overrides()
    findings, result = find_visual(
        state["sheet"],
        post.external_id,
        state["brands"],
        paid_brands=[d.brand for d in state["text"]],
        overrides=overrides,
        client=state["deps"].vision,
    )
    shown = shown_visual(findings.items, post.external_id, overrides)
    return {"visual": result, "visual_findings": shown}


def _visual_detail(state: AnalyzeState, update: Update) -> str:
    shown: list[VisualFinding] = update["visual_findings"]
    if not shown:
        return "No brand seen on the contact sheet"
    return "Seen: " + ", ".join(f"{f.brand} (tile {f.tile_index})" for f in shown)


# --- save ----------------------------------------------------------------------------------


def _save(state: AnalyzeState) -> Update:
    if state["cancelled"].is_set():
        raise RuntimeError("The run ended before the analysis was saved")
    deps = state["deps"]
    findings = Findings(
        post=state["post"],
        transcript=state.get("transcript"),
        chunks=state.get("chunks", []),
        text=state["text"],
        audio=state.get("audio", []),
        sheet=state.get("sheet"),
        visual=state.get("visual"),
        visual_findings=state.get("visual_findings", []),
    )
    with closing(connect()) as conn:
        creator_id = find_roster_creator(
            conn,
            state["org_id"],
            channel_id=state.get("channel_id"),
            tiktok_handle=state.get("handle"),
        )
        item_id = None
        if creator_id is not None:
            item_id = write_roster_post(
                conn,
                state["org_id"],
                creator_id,
                findings,
                state["brands"],
                state["disclosures"],
                deps.audio.collection,
                deps.http,
            )
        analysis = save_analysis(
            conn,
            state["org_id"],
            state["target"].url,
            findings,
            creator_id,
            item_id,
            state["media_base"],
        )
    return {"analysis_id": analysis.id, "on_roster": creator_id is not None}


def _save_detail(state: AnalyzeState, update: Update) -> str:
    if update["on_roster"]:
        return f"Analysis {update['analysis_id']} saved · roster creator, ledger updated"
    return f"Analysis {update['analysis_id']} saved · not on the roster, ledger unchanged"


def _save_step() -> Any:
    return step("save_analysis", _save, _save_detail, result_id=lambda u: u["analysis_id"])


def build_youtube_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """{fetch_metadata, fetch_transcript} → detect_text → detect_audio_mentions →
    save_analysis."""
    graph = StateGraph(AnalyzeState)
    nodes = {
        "fetch_metadata": step("fetch_metadata", _youtube_meta, _meta_detail),
        "fetch_transcript": step("fetch_transcript", _transcript, _transcript_detail),
        "detect_text": step("detect_text", _text, _text_detail),
        "detect_audio_mentions": step("detect_audio_mentions", _audio, _audio_detail),
        "save_analysis": _save_step(),
    }
    for name, node in nodes.items():
        graph.add_node(name, node)  # pyright: ignore[reportUnknownMemberType]
    graph.add_edge(START, "fetch_metadata")
    graph.add_edge(START, "fetch_transcript")
    graph.add_edge(["fetch_metadata", "fetch_transcript"], "detect_text")
    graph.add_edge("detect_text", "detect_audio_mentions")
    graph.add_edge("detect_audio_mentions", "save_analysis")
    graph.add_edge("save_analysis", END)
    return graph.compile()  # pyright: ignore[reportUnknownMemberType]


def build_tiktok_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """fetch_metadata → detect_text → build_contact_sheet → detect_visual_brands →
    save_analysis."""
    graph = StateGraph(AnalyzeState)
    order = [
        ("fetch_metadata", step("fetch_metadata", _tiktok_meta, _meta_detail)),
        ("detect_text", step("detect_text", _text, _text_detail)),
        (
            "build_contact_sheet",
            step("build_contact_sheet", _sheet, lambda s, u: "Contact sheet ready (9 frames)"),
        ),
        ("detect_visual_brands", step("detect_visual_brands", _visual, _visual_detail)),
        ("save_analysis", _save_step()),
    ]
    previous = START
    for name, node in order:
        graph.add_node(name, node)  # pyright: ignore[reportUnknownMemberType]
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph.compile()  # pyright: ignore[reportUnknownMemberType]


def run_url_analysis(
    org_id: int, target: PostUrl, deps: AnalyzeDeps, media_base: str
) -> AsyncIterator[RunEvent]:
    """The run's events; the last `done` is `save_analysis`, with the analysis id."""
    cancelled = threading.Event()
    state: dict[str, Any] = {
        "cancelled": cancelled,
        "org_id": org_id,
        "target": target,
        "deps": deps,
        "media_base": media_base,
    }
    if target.platform == "youtube":
        return stream_events(build_youtube_graph(), state, cancelled, YOUTUBE_RUN_TIMEOUT_S)
    return stream_events(build_tiktok_graph(), state, cancelled, TIKTOK_RUN_TIMEOUT_S)
