import sqlite3
from pathlib import Path

import httpx2
import pytest

from app.config import data_dir
from app.models.schemas import CreatorCreate
from app.services.orgs import add_creator, create_org, slugify
from app.services.youtube import YouTubeClient
from scripts import avatars as avatars_cli
from scripts.seed_org import DEMO_ORG_NAME
from tests.test_avatars import JPEG, FakeYouTube


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No .env, a fake YouTube client and downloads served from memory."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setattr(avatars_cli, "load_env", lambda: None)
    images = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, content=JPEG, headers={"content-type": "image/jpeg"}
            )
        )
    )

    def clients(refresh: bool) -> tuple[YouTubeClient | None, str | None, httpx2.Client | None]:
        return FakeYouTube(), None, images

    monkeypatch.setattr(avatars_cli, "clients", clients)


def test_backfill_names_each_creator_and_counts(
    conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    add_creator(conn, demo.id, CreatorCreate(name="Ana", youtube_channel_id="UCana"))
    add_creator(conn, demo.id, CreatorCreate(name="Ion", instagram_handle="ion"))
    assert avatars_cli.main(["--org", slugify(DEMO_ORG_NAME)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "Ana: picture saved",
        "Ion: no picture found",
        "1 of 2 creators have a picture",
    ]


def test_a_file_is_stored_for_one_creator(
    conn: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    demo = create_org(conn, DEMO_ORG_NAME)
    ion, _ = add_creator(conn, demo.id, CreatorCreate(name="Ion", instagram_handle="ion"))
    source = tmp_path / "ion.png"
    source.write_bytes(JPEG)
    assert avatars_cli.main(["--creator", str(ion.id), "--file", str(source)]) == 0
    assert "Ion: picture saved" in capsys.readouterr().out
    assert (data_dir() / f"media/avatars/{ion.id}.jpg").read_bytes() == JPEG
    row = conn.execute("SELECT avatar_url FROM creators WHERE id = ?", (ion.id,)).fetchone()
    assert row["avatar_url"] == f"/media/avatars/{ion.id}.jpg"
