import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.services.google_oauth import TokenSet
from app.services.token_store import (
    delete_tokens,
    load_tokens,
    save_tokens,
    tokens_path,
    update_tokens,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_token_store_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    tokens = TokenSet("ya29.A", "1//A", 99.0, "scope")
    ref = save_tokens(tokens, "UC1")
    other = save_tokens(tokens, "UC2")
    assert ref != other
    assert tokens_path() == tmp_path / "secrets" / "youtube_tokens.json"
    stored = json.loads(tokens_path().read_text(encoding="utf-8"))
    assert stored[ref]["channel_id"] == "UC1"
    assert stored[ref]["access_token"] == "ya29.A"
    delete_tokens([ref, "missing"])
    stored = json.loads(tokens_path().read_text(encoding="utf-8"))
    assert ref not in stored and other in stored


def test_delete_without_a_file_is_a_no_op(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    delete_tokens(["x"])
    assert not tokens_path().exists()


def test_tokens_path_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "-q", "data/secrets/youtube_tokens.json"],
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0


def test_load_and_update_tokens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    ref = save_tokens(TokenSet("ya29.A", "1//A", 99.0, "scope"), "UC1")
    loaded = load_tokens(ref)
    assert loaded is not None and loaded.refresh_token == "1//A" and loaded.expires_at == 99.0
    update_tokens(ref, TokenSet("ya29.B", "1//A", 199.0, "scope"))
    again = load_tokens(ref)
    assert again is not None and again.access_token == "ya29.B"
    assert json.loads(tokens_path().read_text(encoding="utf-8"))[ref]["channel_id"] == "UC1"
    assert load_tokens("missing") is None


def test_concurrent_saves_keep_every_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    tokens = TokenSet("ya29.A", "1//A", 99.0, "scope")
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(save_tokens, tokens, f"UC{i}") for i in range(40)]
        refs = [f.result() for f in futures]
    stored = json.loads(tokens_path().read_text(encoding="utf-8"))
    assert set(refs) == set(stored)
