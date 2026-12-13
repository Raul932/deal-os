import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import REPO_ROOT, shared_root
from app.services import cache
from app.services.cache import CacheMissError, JsonValue, cached, request_key
from app.services.cache import cache_root as real_cache_root


@pytest.fixture(autouse=True)
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()
    return tmp_path


class Counter:
    def __init__(self, value: JsonValue) -> None:
        self.calls = 0
        self.value = value

    def __call__(self) -> JsonValue:
        self.calls += 1
        return self.value


def test_same_request_same_key() -> None:
    assert request_key("yt", {"a": 1, "b": [2]}) == request_key("yt", {"b": [2], "a": 1})
    assert request_key("yt", {"a": 1}) != request_key("tt", {"a": 1})
    assert request_key("yt", {"a": 1}) != request_key("yt", {"a": 2})
    assert len(request_key("yt", {})) == 64


def test_second_call_is_a_hit() -> None:
    fetch = Counter({"x": 1})
    first = cached("yt", {"q": 1}, fetch)
    second = cached("yt", {"q": 1}, fetch)
    assert fetch.calls == 1
    assert first == second == {"x": 1}
    assert (cache.stats.hits, cache.stats.misses) == (1, 1)


def test_file_location(cache_dir: Path) -> None:
    cached("yt", {"q": 1}, Counter([1]))
    assert (cache_dir / "cache" / "yt" / f"{request_key('yt', {'q': 1})}.json").is_file()


def test_unicode_round_trip(cache_dir: Path) -> None:
    value: JsonValue = {"t": "Mulțumesc ș 🔥"}
    cached("yt", {"q": 1}, Counter(value))
    assert cached("yt", {"q": 1}, Counter(None)) == value
    text = (cache_dir / "cache" / "yt" / f"{request_key('yt', {'q': 1})}.json").read_text(
        encoding="utf-8"
    )
    assert "ț" in text and "\\u021b" not in text


def test_refresh_refetches() -> None:
    cached("yt", {"q": 1}, Counter("old"))
    fetch = Counter("new")
    assert cached("yt", {"q": 1}, fetch, refresh=True) == "new"
    assert fetch.calls == 1
    assert cached("yt", {"q": 1}, Counter("unused")) == "new"


def test_demo_mode_miss_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    cached("yt", {"q": 1}, Counter("hit"))
    monkeypatch.setenv("DEMO_MODE", "1")
    fetch = Counter("x")
    with pytest.raises(CacheMissError):
        cached("yt", {"q": 2}, fetch)
    assert fetch.calls == 0
    assert cached("yt", {"q": 1}, fetch) == "hit"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_shared_root_is_main_checkout() -> None:
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert shared_root() == Path(common).parent
    if Path(common).parent.resolve() == REPO_ROOT.resolve():
        assert shared_root().resolve() == REPO_ROOT.resolve()


def test_every_data_folder_shares_one_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache, "cache_root", real_cache_root)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "shared"))
    fetch = Counter("answer")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "copy-a"))
    assert cached("llm", {"prompt": "p"}, fetch) == "answer"
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "copy-b"))
    assert cached("llm", {"prompt": "p"}, fetch) == "answer"
    assert fetch.calls == 1
    assert len(list((tmp_path / "shared" / "llm").glob("*.json"))) == 1
    assert not (tmp_path / "copy-a" / "cache").exists()


def test_an_answer_in_the_old_local_cache_is_copied_not_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cached("images", {"prompt": "p"}, Counter("old picture"))  # this data folder's own cache
    monkeypatch.setattr(cache, "cache_root", real_cache_root)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "shared"))
    fetch = Counter("new picture")
    assert cached("images", {"prompt": "p"}, fetch) == "old picture"
    assert fetch.calls == 0
    assert len(list((tmp_path / "shared" / "images").glob("*.json"))) == 1


def test_is_cached_sees_the_shared_cache_and_the_old_local_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request: dict[str, JsonValue] = {"prompt": "p"}
    assert not cache.is_cached("images", request)
    cached("images", request, Counter("old picture"))  # this data folder's own cache
    assert cache.is_cached("images", request)  # in the folder's old local cache only
    monkeypatch.setattr(cache, "cache_root", real_cache_root)
    monkeypatch.setenv("CACHE_DIR", str(tmp_path / "shared"))
    assert cache.is_cached("images", request)  # still: it is free to read
    assert not cache.is_cached("images", {"prompt": "other"})
    cached("images", request, Counter("new"), refresh=True)  # written to the shared cache
    assert (tmp_path / "shared" / "images").is_dir()
    assert cache.is_cached("images", request)


def test_cache_root_defaults_to_the_main_checkout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CACHE_DIR", raising=False)
    assert real_cache_root() == shared_root() / "data" / "cache"
