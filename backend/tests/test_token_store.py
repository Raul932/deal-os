import json
import subprocess
from pathlib import Path

import pytest

from app.services.google_oauth import TokenSet
from app.services.token_store import delete_tokens, save_tokens, tokens_path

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
