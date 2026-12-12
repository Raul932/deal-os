"""Transcripts of YouTube videos for Layer 2: captions in `ro`, then `en`, or Groq Whisper for
demo creators whose video has none; cut into 30-second chunks that keep each line with its
second. Every fetched transcript, and "this video has no captions", is cached on disk; a
blocked request is not."""

import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

import httpx2
import requests
import yaml

from app.config import BACKEND_ROOT, data_dir
from app.services.cache import CacheMissError, JsonValue, as_dict, as_list, as_str, cached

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
    has no captions in `languages` or cannot be read at all (age-restricted, unplayable).
    Raises `TranscriptBlockedError` when YouTube blocks the request or the network fails."""
    from youtube_transcript_api import (
        AgeRestricted,
        CouldNotRetrieveTranscript,
        InvalidVideoId,
        NoTranscriptFound,
        TranscriptsDisabled,
        VideoUnavailable,
        VideoUnplayable,
        YouTubeTranscriptApi,
    )

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=list(languages))
    except (
        TranscriptsDisabled,
        NoTranscriptFound,
        VideoUnavailable,
        VideoUnplayable,
        AgeRestricted,
        InvalidVideoId,
    ):  # states of the video itself, not a block: retrying will not help
        return None
    except CouldNotRetrieveTranscript as error:
        raise TranscriptBlockedError(type(error).__name__) from None
    except requests.RequestException as error:  # network down or DNS: retry on the next run
        raise TranscriptBlockedError(f"network: {type(error).__name__}") from None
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


# --- Whisper fallback ---------------------------------------------------------------------

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
WHISPER_MODEL = "whisper-large-v3"
MAX_AUDIO_BYTES = 25 * 1024 * 1024


# 32 kbps mono MP3 is about 14 MB an hour: 100 minutes stays under Groq's 25 MB.
MAX_AUDIO_SECONDS = 100 * 60


class WhisperError(RuntimeError):
    """Whisper could not transcribe the video. The message is a reason, never the key."""


class AudioTooLargeError(WhisperError):
    """The audio is too long or too big for Groq. The outcome is cached, so it is not retried."""


AudioDownloader = Callable[[str, Path], Path]


def download_audio(video_id: str, dest_dir: Path) -> Path:
    """yt-dlp's best audio, made 16 kHz mono MP3 at 32 kbps by FFmpeg, in `dest_dir`."""
    from yt_dlp import YoutubeDL  # pyright: ignore[reportMissingTypeStubs]

    options: dict[str, object] = {
        "format": "bestaudio/best",
        "outtmpl": str(dest_dir / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "32"}
        ],
        "postprocessor_args": {"extractaudio": ["-ac", "1", "-ar", "16000"]},
    }
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with YoutubeDL(options) as ydl:  # pyright: ignore[reportArgumentType]
            info = ydl.extract_info(url, download=False)  # metadata only: no audio yet
            duration = info.get("duration")  # pyright: ignore[reportUnknownMemberType]
            if isinstance(duration, int | float) and duration > MAX_AUDIO_SECONDS:
                raise AudioTooLargeError(
                    f"video is {int(duration) // 60} min, over the {MAX_AUDIO_SECONDS // 60} min"
                    " limit for Groq's 25 MB"
                )
            ydl.download([url])
    except WhisperError:
        raise
    except Exception as error:  # yt-dlp raises its own DownloadError and FFmpeg errors
        raise WhisperError(f"audio download failed: {type(error).__name__}") from None
    found = sorted(dest_dir.glob("*.mp3"))
    if not found:
        raise WhisperError("audio download produced no MP3 (is FFmpeg installed?)")
    return found[0]


def _whisper_request(
    video_id: str, api_key: str | None, http: httpx2.Client, downloader: AudioDownloader
) -> JsonValue:
    if not api_key:
        raise WhisperError("GROQ_API_KEY is not set")
    with tempfile.TemporaryDirectory(dir=data_dir()) as tmp:
        try:
            audio = downloader(video_id, Path(tmp))
        except AudioTooLargeError as error:
            return {"too_large": str(error)}
        try:
            if audio.stat().st_size > MAX_AUDIO_BYTES:
                return {"too_large": "audio is over Groq's 25 MB limit"}
            try:
                response = http.post(
                    GROQ_URL,
                    data={"model": WHISPER_MODEL, "response_format": "verbose_json"},
                    files={"file": (audio.name, audio.read_bytes(), "audio/mpeg")},
                    headers={"Authorization": f"Bearer {api_key}"},
                )
            except httpx2.HTTPError as error:
                raise WhisperError(f"Groq request failed: {type(error).__name__}") from None
        finally:
            audio.unlink(missing_ok=True)
    if response.status_code >= 300:
        raise WhisperError(f"Groq returned {response.status_code}")
    try:
        data = as_dict(cast(JsonValue, response.json()))
    except ValueError:
        raise WhisperError("Groq returned a body that is not JSON") from None
    lines = [
        {"start": seg.get("start"), "text": (as_str(seg.get("text")) or "").strip()}
        for seg in map(as_dict, as_list(data.get("segments")))
    ]
    return {"language": as_str(data.get("language")), "lines": cast(JsonValue, lines)}


def whisper_transcript(
    video_id: str,
    *,
    api_key: str | None,
    http: httpx2.Client,
    downloader: AudioDownloader = download_audio,
    refresh: bool = False,
) -> Transcript:
    """Groq Whisper on the video's audio, cached. The audio file is always deleted."""
    stored = as_dict(
        cached(
            "groq_whisper",
            {"video_id": video_id, "model": WHISPER_MODEL},
            lambda: _whisper_request(video_id, api_key, http, downloader),
            refresh=refresh,
        )
    )
    too_large = as_str(stored.get("too_large"))
    if too_large:
        raise AudioTooLargeError(too_large)
    return Transcript(
        video_id, "whisper", as_str(stored.get("language")), _parse_lines(stored.get("lines"))
    )


TranscriptStatus = Literal["captions", "whisper", "no_captions", "blocked", "error"]


@dataclass(frozen=True)
class TranscriptOutcome:
    transcript: Transcript | None
    status: TranscriptStatus
    note: str | None = None


@dataclass(frozen=True)
class TranscriptSources:
    fetcher: CaptionFetcher
    downloader: AudioDownloader
    http: httpx2.Client
    groq_key: str | None


def get_transcript(
    video_id: str, *, demo: bool, sources: TranscriptSources, refresh: bool = False
) -> TranscriptOutcome:
    """Captions first; without them, Whisper for a demo creator, else skipped. Never raises for
    a blocked request, a Whisper failure or a DEMO_MODE cache miss: those are outcomes."""
    try:
        captions = fetch_captions(video_id, fetcher=sources.fetcher, refresh=refresh)
        if captions is not None:
            return TranscriptOutcome(captions, "captions")
        if not demo:
            return TranscriptOutcome(None, "no_captions")
        transcript = whisper_transcript(
            video_id,
            api_key=sources.groq_key,
            http=sources.http,
            downloader=sources.downloader,
            refresh=refresh,
        )
        return TranscriptOutcome(transcript, "whisper")
    except TranscriptBlockedError as error:
        return TranscriptOutcome(None, "blocked", f"YouTube blocked the request ({error})")
    except (WhisperError, CacheMissError) as error:
        return TranscriptOutcome(None, "error", str(error))
