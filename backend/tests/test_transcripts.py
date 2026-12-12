from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest

from app.services.cache import JsonValue
from app.services.transcripts import (
    MAX_AUDIO_BYTES,
    AudioTooLargeError,
    CaptionFetcher,
    Transcript,
    TranscriptBlockedError,
    TranscriptLine,
    TranscriptSources,
    chunk_transcript,
    fetch_captions,
    get_transcript,
    load_demo_creators,
    youtube_captions,
)


def lines(*pairs: tuple[float, str]) -> list[TranscriptLine]:
    return [TranscriptLine(s, t) for s, t in pairs]


def test_chunks_are_30_second_windows() -> None:
    chunks = chunk_transcript(
        lines((0.5, "salut"), (12.0, "azi"), (29.9, "vorbim"), (31.0, "despre"), (95.2, "final"))
    )
    assert [(c.start_sec, c.end_sec) for c in chunks] == [(0, 30), (30, 60), (90, 120)]
    assert chunks[0].text == "salut azi vorbim"
    assert chunks[1].lines[0].start_sec == 31.0


def test_chunks_skip_empty_lines_and_keep_time_order() -> None:
    chunks = chunk_transcript(lines((40.0, "doi"), (3.0, "  "), (5.0, "unu  \n de")))
    assert [(c.start_sec, c.text) for c in chunks] == [(0, "unu de"), (30, "doi")]


def test_fetch_captions_asks_ro_then_en_and_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    calls: list[tuple[str, tuple[str, ...]]] = []

    def fetcher(video_id: str, languages: Sequence[str]) -> JsonValue:
        calls.append((video_id, tuple(languages)))
        return {"language": "ro", "lines": [{"start": 1.5, "text": "Salut"}]}

    first = fetch_captions("abc", fetcher=fetcher)
    second = fetch_captions("abc", fetcher=fetcher)
    assert first == second == Transcript("abc", "captions", "ro", (TranscriptLine(1.5, "Salut"),))
    assert calls == [("abc", ("ro", "en"))]
    assert list((tmp_path / "cache" / "youtube_transcript").glob("*.json"))


def test_no_captions_is_cached_as_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    calls: list[str] = []

    def fetcher(video_id: str, languages: Sequence[str]) -> JsonValue:
        calls.append(video_id)
        return None

    assert fetch_captions("abc", fetcher=fetcher) is None
    assert fetch_captions("abc", fetcher=fetcher) is None
    assert calls == ["abc"]


def test_blocked_is_not_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    def fetcher(video_id: str, languages: Sequence[str]) -> JsonValue:
        raise TranscriptBlockedError("blocked")

    with pytest.raises(TranscriptBlockedError):
        fetch_captions("abc", fetcher=fetcher)
    assert not list((tmp_path / "cache" / "youtube_transcript").glob("*.json"))


def test_load_demo_creators_folds_case(tmp_path: Path) -> None:
    path = tmp_path / "demo.yaml"
    path.write_text('whisper_creators: [Selly, "Carla\'s Dreams"]\n', encoding="utf-8")
    assert load_demo_creators(path) == {"selly", "carla's dreams"}


def test_shipped_demo_creators_file_loads() -> None:
    assert "inna" in load_demo_creators()


# --- Task 2: Whisper fallback ----------------------------------------------------------


class Downloads:
    """A fake downloader: writes `size` bytes into `dest_dir` and records each call."""

    def __init__(self, size: int = 100) -> None:
        self.size = size
        self.calls: list[str] = []
        self.files: list[Path] = []

    def __call__(self, video_id: str, dest_dir: Path) -> Path:
        self.calls.append(video_id)
        path = dest_dir / f"{video_id}.mp3"
        path.write_bytes(b"\0" * self.size)
        self.files.append(path)
        return path


GROQ_ANSWER: JsonValue = {
    "language": "romanian",
    "segments": [{"start": 3.2, "end": 6.0, "text": " Salut tuturor"}],
}


def groq(
    answer: JsonValue = GROQ_ANSWER, status: int = 200
) -> tuple[httpx2.Client, list[httpx2.Request]]:
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        request.read()
        requests.append(request)
        return httpx2.Response(status, json=answer)

    return httpx2.Client(transport=httpx2.MockTransport(handler)), requests


def no_captions(video_id: str, languages: Sequence[str]) -> JsonValue:
    return None


def sources(
    http: httpx2.Client,
    downloads: Downloads,
    key: str | None = "gsk-test",
    fetcher: CaptionFetcher = no_captions,
) -> TranscriptSources:
    return TranscriptSources(fetcher=fetcher, downloader=downloads, http=http, groq_key=key)


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_non_demo_without_captions_is_skipped(data: Path) -> None:
    http, requests = groq()
    downloads = Downloads()
    outcome = get_transcript("v1", demo=False, sources=sources(http, downloads))
    assert outcome.status == "no_captions"
    assert outcome.transcript is None
    assert downloads.calls == []
    assert requests == []


def test_demo_without_captions_uses_whisper(data: Path) -> None:
    http, requests = groq()
    downloads = Downloads()
    outcome = get_transcript("v1", demo=True, sources=sources(http, downloads))
    assert outcome.status == "whisper"
    assert outcome.transcript is not None
    assert outcome.transcript.source == "whisper"
    assert outcome.transcript.language == "romanian"
    assert outcome.transcript.lines == (TranscriptLine(3.2, "Salut tuturor"),)
    assert len(requests) == 1
    body = requests[0].content
    assert b"whisper-large-v3" in body
    assert b"verbose_json" in body
    assert requests[0].headers["authorization"] == "Bearer gsk-test"
    assert downloads.files and not downloads.files[0].exists()


def test_whisper_is_cached(data: Path) -> None:
    http, requests = groq()
    downloads = Downloads()
    get_transcript("v1", demo=True, sources=sources(http, downloads))
    again = get_transcript("v1", demo=True, sources=sources(http, downloads))
    assert again.status == "whisper"
    assert downloads.calls == ["v1"]
    assert len(requests) == 1


def test_whisper_without_key_is_an_error_without_download(data: Path) -> None:
    http, requests = groq()
    downloads = Downloads()
    outcome = get_transcript("v1", demo=True, sources=sources(http, downloads, key=None))
    assert outcome.status == "error"
    assert outcome.note is not None and "GROQ_API_KEY" in outcome.note
    assert downloads.calls == []
    assert requests == []


def test_whisper_rejects_big_file(data: Path) -> None:
    http, requests = groq()
    downloads = Downloads(size=MAX_AUDIO_BYTES + 1)
    outcome = get_transcript("v1", demo=True, sources=sources(http, downloads))
    assert outcome.status == "error"
    assert requests == []
    assert not downloads.files[0].exists()


def test_whisper_http_error_is_reported_without_key(data: Path) -> None:
    http, _ = groq({"error": "nope"}, status=401)
    outcome = get_transcript("v1", demo=True, sources=sources(http, Downloads()))
    assert outcome.status == "error"
    assert outcome.note is not None and "401" in outcome.note
    assert "gsk-test" not in outcome.note


@pytest.mark.parametrize("demo", [False, True])
def test_blocked_captions_report_blocked(data: Path, demo: bool) -> None:
    def blocked(video_id: str, languages: Sequence[str]) -> JsonValue:
        raise TranscriptBlockedError("RequestBlocked")

    http, requests = groq()
    downloads = Downloads()
    outcome = get_transcript("v1", demo=demo, sources=sources(http, downloads, fetcher=blocked))
    assert outcome.status == "blocked"
    assert downloads.calls == []
    assert requests == []


def test_captions_come_first(data: Path) -> None:
    def fetcher(video_id: str, languages: Sequence[str]) -> JsonValue:
        return {"language": "ro", "lines": [{"start": 0.0, "text": "salut"}]}

    http, requests = groq()
    downloads = Downloads()
    outcome = get_transcript("v1", demo=True, sources=sources(http, downloads, fetcher=fetcher))
    assert outcome.status == "captions"
    assert requests == []
    assert downloads.calls == []


def test_demo_mode_miss_is_an_error(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    http, _ = groq()
    outcome = get_transcript("v1", demo=True, sources=sources(http, Downloads()))
    assert outcome.status == "error"
    assert outcome.note is not None and "DEMO_MODE" in outcome.note


def test_network_error_is_blocked_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    import requests
    from youtube_transcript_api import YouTubeTranscriptApi

    def fetch(self: object, video_id: str, languages: Sequence[str] = ("en",)) -> object:
        raise requests.ConnectionError("Failed to resolve 'www.youtube.com'")

    monkeypatch.setattr(YouTubeTranscriptApi, "fetch", fetch)
    with pytest.raises(TranscriptBlockedError, match="ConnectionError"):
        youtube_captions("abc", ["ro", "en"])


@pytest.mark.parametrize("name", ["AgeRestricted", "VideoUnplayable", "InvalidVideoId"])
def test_permanent_video_states_are_no_captions(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    import youtube_transcript_api as yta
    from youtube_transcript_api import YouTubeTranscriptApi

    error_type = getattr(yta, name)

    def fetch(self: object, video_id: str, languages: Sequence[str] = ("en",)) -> object:
        raise error_type.__new__(error_type)

    monkeypatch.setattr(YouTubeTranscriptApi, "fetch", fetch)
    assert youtube_captions("abc", ["ro", "en"]) is None


def test_too_long_audio_is_cached_and_not_downloaded_again(data: Path) -> None:
    """S3: an AudioTooLargeError from the probe is an error outcome, remembered."""
    http, requests = groq()
    calls: list[str] = []

    def long_video(video_id: str, dest_dir: Path) -> Path:
        calls.append(video_id)
        raise AudioTooLargeError("video is 180 min")

    srcs = TranscriptSources(fetcher=no_captions, downloader=long_video, http=http, groq_key="k")
    first = get_transcript("v1", demo=True, sources=srcs)
    again = get_transcript("v1", demo=True, sources=srcs)
    assert first.status == again.status == "error"
    assert again.note is not None and "180 min" in again.note
    assert calls == ["v1"]
    assert requests == []


def test_oversized_file_is_cached_and_not_downloaded_again(data: Path) -> None:
    http, _ = groq()
    downloads = Downloads(size=MAX_AUDIO_BYTES + 1)
    get_transcript("v1", demo=True, sources=sources(http, downloads))
    again = get_transcript("v1", demo=True, sources=sources(http, downloads))
    assert again.status == "error"
    assert downloads.calls == ["v1"]
