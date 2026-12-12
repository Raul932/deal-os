import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import Organization
from app.services.transcripts import TranscriptBlockedError
from app.services.vectors import transcripts_collection
from scripts import transcripts as transcripts_cli
from tests.chroma_fakes import FakeEmbedding
from tests.test_ledger import make_creator_with_posts, seed_sponsors, youtube_post
from tests.test_ledger_audio import SPONSOR_LINES, Captions, FakeClient, deps, superbet


@pytest.fixture(autouse=True)
def no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcripts_cli, "load_env", lambda: None)


def test_cli_prints_mentions_and_counts(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_sponsors(conn, org.id)
    make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog")])
    collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())
    audio = deps(tmp_path, Captions({"y1": SPONSOR_LINES}), FakeClient([superbet()]), collection)
    assert transcripts_cli.main(["--org", org.slug, "--peek", "1"], deps=audio) == 0
    out = capsys.readouterr().out
    assert "Selly: videos 1, captions 1, whisper 0" in out
    assert "MENTIONS" in out
    assert "Superbet" in out and "paid_ad" in out and "t=61s" in out
    assert "https://www.youtube.com/watch?v=y1&t=61s" in out
    assert "PEEK" in out and "| y1 | start " in out


def test_cli_exit_1_when_blocked(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_sponsors(conn, org.id)
    make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog")])
    audio = deps(tmp_path, Captions({"y1": TranscriptBlockedError("IpBlocked")}), FakeClient([]))
    assert transcripts_cli.main(["Selly", "--org", org.slug], deps=audio) == 1
    out = capsys.readouterr().out
    assert "blocked 1" in out
    assert "y1: blocked" in out


def test_cli_unknown_org_or_creator_is_exit_2(
    conn: sqlite3.Connection, org: Organization, tmp_path: Path
) -> None:
    audio = deps(tmp_path, Captions({}), FakeClient([]))
    assert transcripts_cli.main(["--org", "nope"], deps=audio) == 2
    assert transcripts_cli.main(["Nobody", "--org", org.slug], deps=audio) == 2


def test_cli_exit_1_on_errors_and_a_failing_creator_does_not_stop_the_run(
    conn: sqlite3.Connection,
    org: Organization,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_sponsors(conn, org.id)
    make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog")])
    audio = deps(tmp_path, Captions({"y1": SPONSOR_LINES}), FakeClient([superbet()]))
    real = transcripts_cli.detect_audio_creator
    calls: list[int] = []

    def flaky(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("db exploded")
        return real(*args, **kwargs)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(transcripts_cli, "detect_audio_creator", flaky)
    assert transcripts_cli.main(["--org", org.slug], deps=audio) == 1
    out = capsys.readouterr().out
    assert "creator failed: RuntimeError: db exploded" in out
    assert "errors 1" in out
