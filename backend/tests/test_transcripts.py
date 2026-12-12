from collections.abc import Sequence
from pathlib import Path

import pytest

from app.services.cache import JsonValue
from app.services.transcripts import (
    Transcript,
    TranscriptBlockedError,
    TranscriptLine,
    chunk_transcript,
    fetch_captions,
    load_demo_creators,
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
