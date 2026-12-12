"""Reading a catalog track: its theme and the sponsor categories it suits (#141)."""

import json
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api.deps import track_deps
from app.main import app
from app.models.schemas import Organization, OwnAssetCreate, OwnAssetUpdate
from app.services.cache import JsonValue
from app.services.llm import ModelClient
from app.services.orgs import create_org
from app.services.own_assets import AssetInvalid, create_asset, get_asset, update_asset
from app.services.track_themes import LYRICS_LIMIT, lyrics_for, read_track
from app.services.transcripts import TranscriptBlockedError, TranscriptSources, WhisperError
from tests.test_own_assets import NOW, add_asset, add_video

ASSETS = "/api/own-assets"
SONG = "vara, mare, dans "


class FakeReader:
    """Answers each call with the next categories (the last one repeats) and keeps the
    requests it got."""

    def __init__(self, *answers: Sequence[str]) -> None:
        self.answers = answers or (("soft_drinks", "beer"),)
        self.users: list[dict[str, JsonValue]] = []

    @property
    def model_id(self) -> str:
        return "fake-reader"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(json.loads(user.split("\n\nYour previous answer:")[0]))
        names = self.answers[min(len(self.users) - 1, len(self.answers) - 1)]
        return json.dumps(
            {
                "theme": "A summer night at the seaside, dancing until morning.",
                "categories": [{"category": n, "reason": f"Summer fun suits {n}."} for n in names],
            }
        )


def sources(
    captions: str | None, *, groq_key: str | None = None, whisper_fails: bool = False
) -> TranscriptSources:
    """Captions that say `captions` (None: the video has none). Whisper, when a key is set,
    fails if `whisper_fails`, else it must not be reached."""

    def fetcher(video_id: str, languages: Sequence[str]) -> JsonValue:
        if captions is None:
            return None
        return {"language": "ro", "lines": [{"start": 0.0, "text": captions}]}

    def downloader(video_id: str, dest_dir: Path) -> Path:
        if whisper_fails:
            raise WhisperError("audio download failed: DownloadError")
        raise AssertionError("Whisper reached")

    offline = httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(500)))
    return TranscriptSources(fetcher, downloader, offline, groq_key)


def add_track(conn: sqlite3.Connection, org_id: int, *, video: bool = True) -> int:
    """A catalog track, linked to a label artist's video unless `video` is False."""
    content_item_id = (
        add_video(conn, org_id, "DJ Project", "DJ Project - Vara la mare", 99_000)
        if video
        else None
    )
    asset = create_asset(
        conn,
        org_id,
        OwnAssetCreate(
            kind="music_sync",
            name="Vara la mare",
            price_eur=8000,
            content_item_id=content_item_id,
        ),
        NOW,
    )
    return asset.id


@pytest.fixture
def use_sources() -> Iterator[list[TranscriptSources]]:
    """Set `use_sources.append(fake)`; the read route gets the last one."""
    found: list[TranscriptSources] = []
    app.dependency_overrides[track_deps] = lambda: found[-1]
    yield found
    app.dependency_overrides.pop(track_deps, None)


def test_read_with_captions(conn: sqlite3.Connection, org: Organization) -> None:
    track = add_track(conn, org.id)
    fake = FakeReader()

    row = read_track(conn, org.id, track, client=fake, sources=sources(SONG * 1000))

    sent = fake.users[0]
    assert isinstance(sent["lyrics"], str) and len(sent["lyrics"]) == LYRICS_LIMIT
    assert sent["lyrics"].startswith("vara, mare, dans vara")
    assert (sent["title"], sent["artist"]) == ("DJ Project - Vara la mare", "DJ Project")
    assert isinstance(sent["categories"], list) and "soft_drinks" in sent["categories"]
    assert row is not None
    assert row.theme == "A summer night at the seaside, dancing until morning."
    assert row.categories == ["soft_drinks", "beer"]
    assert row.category_reasons == {
        "soft_drinks": "Summer fun suits soft_drinks.",
        "beer": "Summer fun suits beer.",
    }
    assert row.categories_source == "lyrics"


def test_read_without_captions_or_key_uses_the_title(
    conn: sqlite3.Connection, org: Organization
) -> None:
    track = add_track(conn, org.id)
    fake = FakeReader()

    row = read_track(conn, org.id, track, client=fake, sources=sources(None, groq_key=None))

    assert fake.users[0]["lyrics"] is None
    assert fake.users[0]["title"] == "DJ Project - Vara la mare"
    assert row is not None and row.categories_source == "title"
    assert row.categories == ["soft_drinks", "beer"]


def test_whisper_failure_falls_back_to_the_title(
    conn: sqlite3.Connection, org: Organization
) -> None:
    track = add_track(conn, org.id)
    fake = FakeReader()

    row = read_track(
        conn, org.id, track, client=fake, sources=sources(None, groq_key="k", whisper_fails=True)
    )

    assert fake.users[0]["lyrics"] is None
    assert row is not None and row.categories_source == "title"


def test_lyrics_for_never_raises_on_a_blocked_request() -> None:
    def blocked(video_id: str, languages: Sequence[str]) -> JsonValue:
        raise TranscriptBlockedError("RequestBlocked")

    base = sources(None)
    assert lyrics_for("vid", TranscriptSources(blocked, base.downloader, base.http, None)) is None


def test_unknown_category_is_retried_then_refused(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
    use_sources: list[TranscriptSources],
) -> None:
    track = add_track(conn, org.id)
    before = get_asset(conn, org.id, track)
    fake = FakeReader(("yachts",))
    use_llm.append(fake)
    use_sources.append(sources(SONG))

    response = client.post(f"{ASSETS}/{track}/read", headers=org_headers)

    assert response.status_code == 502
    assert len(fake.users) == 2
    assert get_asset(conn, org.id, track) == before


def test_a_repeated_category_is_retried(conn: sqlite3.Connection, org: Organization) -> None:
    track = add_track(conn, org.id)
    fake = FakeReader(("beer", "beer"), ("beer",))

    row = read_track(conn, org.id, track, client=fake, sources=sources(SONG))

    assert len(fake.users) == 2
    assert row is not None and row.categories == ["beer"]


def test_read_route_returns_the_asset(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
    use_sources: list[TranscriptSources],
) -> None:
    track = add_track(conn, org.id)
    use_llm.append(FakeReader())
    use_sources.append(sources(SONG))

    body = client.post(f"{ASSETS}/{track}/read", headers=org_headers).json()

    assert body["categories"] == ["soft_drinks", "beer"]
    assert body["category_reasons"]["beer"] == "Summer fun suits beer."
    assert body["categories_source"] == "lyrics"
    assert body["artist"] == "DJ Project"


def test_a_hand_typed_track_reads_from_its_name(
    conn: sqlite3.Connection, org: Organization
) -> None:
    track = add_track(conn, org.id, video=False)
    fake = FakeReader()

    row = read_track(conn, org.id, track, client=fake, sources=sources(None))

    assert fake.users[0] == {
        "title": "Vara la mare",
        "artist": None,
        "lyrics": None,
        "categories": fake.users[0]["categories"],
    }
    assert row is not None and row.categories_source == "title"


def test_reading_an_event_is_refused(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    event = add_asset(conn, org.id, "Beach, Please!")
    use_llm.append(FakeReader())

    assert client.post(f"{ASSETS}/{event.id}/read", headers=org_headers).status_code == 422
    with pytest.raises(AssetInvalid):
        read_track(conn, org.id, event.id, client=FakeReader(), sources=sources(None))


def test_reading_another_organizations_track_is_not_found(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    use_llm: list[ModelClient],
) -> None:
    track = add_track(conn, org.id)
    use_llm.append(FakeReader())
    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.post(f"{ASSETS}/{track}/read", headers=other).status_code == 404


def test_user_edit_drops_removed_reasons(conn: sqlite3.Connection, org: Organization) -> None:
    track = add_track(conn, org.id)
    read_track(conn, org.id, track, client=FakeReader(), sources=sources(SONG))

    row = update_asset(conn, org.id, track, OwnAssetUpdate(categories=["beer", "coffee"]))

    assert row is not None
    assert row.categories == ["beer", "coffee"]
    assert row.category_reasons == {"beer": "Summer fun suits beer."}
    assert row.categories_source == "user"


def test_a_re_read_keeps_the_categories_a_person_set(
    conn: sqlite3.Connection, org: Organization
) -> None:
    track = add_track(conn, org.id)
    read_track(conn, org.id, track, client=FakeReader(), sources=sources(SONG))
    update_asset(conn, org.id, track, OwnAssetUpdate(categories=["beer", "coffee"]))

    row = read_track(
        conn, org.id, track, client=FakeReader(("soft_drinks",)), sources=sources(SONG)
    )

    assert row is not None
    assert row.theme == "A summer night at the seaside, dancing until morning."
    assert row.categories == ["beer", "coffee"]
    assert row.category_reasons == {"beer": "Summer fun suits beer."}
    assert row.categories_source == "user"
