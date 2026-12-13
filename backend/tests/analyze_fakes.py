"""Fakes for the Live URL Analyzer: no test reaches YouTube, Apify, a model or ffmpeg."""

import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx2

from app.graphs.url_analysis import AnalyzeDeps
from app.services.cache import JsonValue
from app.services.ledger import AudioDeps
from app.services.llm import LlmError, ModelClient
from app.services.transcripts import TranscriptSources
from app.services.youtube import YouTubeClient
from tests.test_ledger import COKE_TILE_4, JPEG, FakeTools, FakeVision

FIXTURES = Path(__file__).parent / "fixtures"
VIDEO_ID = "dQw4w9WgXcQ"
YOUTUBE_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
TIKTOK_ID = "7312345678901234567"
TIKTOK_URL = f"https://www.tiktok.com/@mara.stan/video/{TIKTOK_ID}"

RED_BULL_LINES: JsonValue = {
    "language": "ro",
    "lines": [
        {"start": 2.0, "text": "salut tuturor"},
        {"start": 61.4, "text": "multumim red bull pentru"},
        {"start": 64.0, "text": "sustinere"},
        {"start": 70.0, "text": "folositi codul brand x pentru reducere"},
    ],
}

RED_BULL_SPOKEN: dict[str, JsonValue] = {
    "brand": "Red Bull",
    "is_sponsored": True,
    "quote": "multumim red bull pentru sustinere",
    "timestamp_sec": 61,
    "confidence": 0.9,
}


def video_body(channel_id: str = "UC1") -> dict[str, Any]:
    body = json.loads((FIXTURES / "youtube" / "video.json").read_text(encoding="utf-8"))
    body["items"][0]["snippet"]["channelId"] = channel_id
    return body


def youtube(channel_id: str = "UC1", missing: bool = False) -> YouTubeClient:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"items": []} if missing else video_body(channel_id))

    return YouTubeClient("KEY", httpx2.Client(transport=httpx2.MockTransport(handler)))


class Captions:
    """A caption fetcher that answers every video the same way (None: no captions)."""

    def __init__(self, answer: JsonValue) -> None:
        self.answer = answer
        self.calls: list[str] = []

    def __call__(self, video_id: str, languages: Sequence[str]) -> JsonValue:
        self.calls.append(video_id)
        return self.answer


class FakeModel:
    def __init__(self, mentions: list[dict[str, JsonValue]]) -> None:
        self.answer = json.dumps({"mentions": mentions})
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls += 1
        return self.answer


class FakeAdModel:
    """The ad check's model: answers `{"brands": [...]}` and counts its calls."""

    def __init__(self, brands: list[dict[str, JsonValue]]) -> None:
        self.answer = json.dumps({"brands": brands})
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "fake-ad"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.calls += 1
        return self.answer


class SlowModel(FakeAdModel):
    """Answers too late, then fails: the late thread caches nothing outside the test."""

    def __init__(self, seconds: float) -> None:
        super().__init__([])
        self.seconds = seconds

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        time.sleep(self.seconds)
        raise LlmError("too late")


class FailingModel:
    """Every call fails, as an unreachable model does."""

    @property
    def model_id(self) -> str:
        return "failing"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        raise LlmError("model unreachable")


def no_download(video_id: str, dest_dir: Path) -> Path:
    raise AssertionError("no audio download expected")


def tiktok_http() -> httpx2.Client:
    """Apify answers with the post fixture; any GET (the cover) gets a JPEG."""
    items = json.loads((FIXTURES / "apify" / "tiktok_post.json").read_text(encoding="utf-8"))

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(201, json=items)
        return httpx2.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def offline() -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"no network call expected: {request.url}")

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def analyze_deps(
    *,
    youtube_client: YouTubeClient | None = None,
    captions: Captions | None = None,
    model: FakeModel | None = None,
    ad_model: ModelClient | None = None,
    tiktok_token: str | None = "TOKEN",
    http: httpx2.Client | None = None,
) -> AnalyzeDeps:
    sources = TranscriptSources(
        fetcher=captions or Captions(RED_BULL_LINES),
        downloader=no_download,
        http=offline(),
        groq_key=None,
    )
    return AnalyzeDeps(
        youtube=youtube_client or youtube(),
        tiktok_token=tiktok_token,
        audio=AudioDeps(
            sources=sources, collection=None, client=model or FakeModel([RED_BULL_SPOKEN])
        ),
        vision=FakeVision({TIKTOK_ID: COKE_TILE_4}),
        run=FakeTools(),
        http=http or tiktok_http(),
        ad_client=ad_model or FakeAdModel([]),
    )
