import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import CreatorCreate
from app.services import llm
from app.services.orgs import add_creator, create_org
from app.services.vectors import comments_collection
from scripts import audience as audience_cli
from scripts.seed_org import DEMO_ORG_NAME
from tests.chroma_fakes import FakeEmbedding
from tests.test_audience import FakeClient, FakeYouTube, with_videos


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(audience_cli, "load_env", lambda: None)
    monkeypatch.setenv("YOUTUBE_API_KEY", "KEY")

    def youtube(key: str, refresh: bool = False) -> FakeYouTube:
        return FakeYouTube(fail_for="Bad")

    monkeypatch.setattr(audience_cli, "YouTubeClient", youtube)
    monkeypatch.setattr(
        audience_cli,
        "comments_collection",
        lambda: comments_collection(tmp_path / "chroma", FakeEmbedding()),
    )

    def fast(tier: llm.Tier) -> FakeClient:
        return FakeClient()

    monkeypatch.setattr(audience_cli, "client_for", fast)


@pytest.mark.usefixtures("cli")
def test_cli_prints_one_line_per_creator(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    with_videos(conn, demo, "Ana", 2)
    assert audience_cli.main(["--roster"]) == 0
    out = capsys.readouterr().out
    assert "Ana: videos 2, comments 6, estimated" in out
    assert "cache hits" in out and "misses" in out


@pytest.mark.usefixtures("cli")
def test_cli_exit_1_on_a_creator_error(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    with_videos(conn, demo, "Ana", 1)
    with_videos(conn, demo, "Bad", 1)
    assert audience_cli.main(["Ana", "Bad"]) == 1
    out = capsys.readouterr().out
    assert "Bad: FAILED: Bad-v0: commentThreads returned 500" in out


@pytest.mark.usefixtures("cli")
def test_cli_without_youtube_key_is_1(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("YOUTUBE_API_KEY")
    demo = create_org(conn, DEMO_ORG_NAME)
    add_creator(conn, demo.id, CreatorCreate(name="Ana"))
    assert audience_cli.main(["Ana"]) == 1
