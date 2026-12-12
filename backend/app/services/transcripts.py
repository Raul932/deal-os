"""Transcripts of YouTube videos for Layer 2: captions in `ro`, then `en`, cut into 30-second
chunks that keep each caption line with its second. Every fetched transcript, and "this video
has no captions", is cached on disk; a blocked request is not."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

import yaml

from app.config import BACKEND_ROOT
from app.services.cache import JsonValue, as_dict, as_list, as_str, cached

LANGUAGES = ("ro", "en")
CHUNK_SECONDS = 30
DEMO_CREATORS_PATH = BACKEND_ROOT / "config" / "demo_creators.yaml"

TranscriptSource = Literal["captions", "whisper"]


@dataclass(frozen=True)
class TranscriptLine:
    start_sec: float
    text: str


@dataclass(frozen=True)
class Transcript:
    video_id: str
    source: TranscriptSource
    language: str | None
    lines: tuple[TranscriptLine, ...]


@dataclass(frozen=True)
class Chunk:
    start_sec: int
    end_sec: int
    lines: tuple[TranscriptLine, ...]

    @property
    def text(self) -> str:
        return " ".join(" ".join(line.text for line in self.lines).split())


class TranscriptBlockedError(RuntimeError):
    """YouTube refused the request (rate limit or a blocked IP). Never cached."""


CaptionFetcher = Callable[[str, Sequence[str]], JsonValue]


def youtube_captions(video_id: str, languages: Sequence[str]) -> JsonValue:
    """The real fetcher: `{"language", "lines": [{"start", "text"}]}`, or `None` when the video
    has no captions in `languages`. Raises `TranscriptBlockedError` when YouTube blocks it."""
    from youtube_transcript_api import (
        CouldNotRetrieveTranscript,
        NoTranscriptFound,
        TranscriptsDisabled,
        VideoUnavailable,
        YouTubeTranscriptApi,
    )

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=list(languages))
    except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable):
        return None
    except CouldNotRetrieveTranscript as error:
        raise TranscriptBlockedError(type(error).__name__) from None
    return {
        "language": fetched.language_code,
        "lines": [{"start": float(s.start), "text": s.text} for s in fetched.snippets],
    }


def _parse_lines(value: JsonValue) -> tuple[TranscriptLine, ...]:
    out: list[TranscriptLine] = []
    for item in as_list(value):
        line = as_dict(item)
        start, text = line.get("start"), as_str(line.get("text"))
        if isinstance(start, int | float) and not isinstance(start, bool) and text:
            out.append(TranscriptLine(float(start), text))
    return tuple(out)


def fetch_captions(
    video_id: str, *, fetcher: CaptionFetcher = youtube_captions, refresh: bool = False
) -> Transcript | None:
    """The video's captions (`ro`, else `en`), or `None` when it has none. Cached either way."""

    def fetch() -> JsonValue:
        found = fetcher(video_id, LANGUAGES)
        if found is None:
            return {"status": "none"}
        data = as_dict(found)
        return {"status": "ok", "language": data.get("language"), "lines": data.get("lines")}

    stored = as_dict(
        cached(
            "youtube_transcript",
            {"video_id": video_id, "languages": list(LANGUAGES)},
            fetch,
            refresh=refresh,
        )
    )
    if stored.get("status") != "ok":
        return None
    return Transcript(
        video_id, "captions", as_str(stored.get("language")), _parse_lines(stored.get("lines"))
    )


def chunk_transcript(lines: Sequence[TranscriptLine], seconds: int = CHUNK_SECONDS) -> list[Chunk]:
    """Fixed windows by line start: `[0, 30)`, `[30, 60)`, … Empty lines are skipped."""
    windows: dict[int, list[TranscriptLine]] = {}
    for line in sorted(lines, key=lambda x: x.start_sec):
        if not line.text.strip():
            continue
        windows.setdefault(int(line.start_sec // seconds), []).append(line)
    return [
        Chunk(w * seconds, (w + 1) * seconds, tuple(group)) for w, group in sorted(windows.items())
    ]


def load_demo_creators(path: Path = DEMO_CREATORS_PATH) -> frozenset[str]:
    """Case-folded names of the creators whose videos without captions go to Whisper."""
    data = cast(object, yaml.safe_load(path.read_text(encoding="utf-8")))
    names: object = (
        cast(dict[str, object], data).get("whisper_creators") if isinstance(data, dict) else None
    )
    if not isinstance(names, list):
        return frozenset()
    return frozenset(str(n).strip().casefold() for n in cast(list[object], names) if str(n).strip())
