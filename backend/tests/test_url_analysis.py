import sqlite3

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services.contact_sheet import ContactSheet
from app.services.content import IngestedPost, upsert_content_items
from app.services.detection import (
    AudioHit,
    Detection,
    VisualFinding,
    load_brand_terms,
    load_disclosure_terms,
    org_brands,
)
from app.services.ledger import AUDIO_DETECTOR, DETECTOR
from app.services.orgs import add_creator, create_org
from app.services.transcripts import Chunk, Transcript, TranscriptLine
from app.services.url_analysis import (
    Findings,
    Poster,
    find_roster_creator,
    load_analysis,
    load_poster,
    save_analysis,
    write_roster_post,
)
from tests.test_ledger import seed_sponsors

MEDIA = "http://testserver/"
URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def roster(conn: sqlite3.Connection, org_id: int, name: str = "Mara") -> int:
    creator, _ = add_creator(conn, org_id, CreatorCreate(name=name))
    conn.execute(
        "UPDATE creators SET youtube_channel_id = 'UC1', tiktok_handle = '@Mara.Stan' WHERE id = ?",
        (creator.id,),
    )
    conn.commit()
    return creator.id


def video(posted_at: str | None = "2026-12-10T18:00:00Z") -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id="dQw4w9WgXcQ",
        url=URL,
        title="Vlog la mare cu Red Bull #ad",
        caption="Multumim Red Bull",
        posted_at=posted_at,
        views=1000,
        comments_count=10,
    )


LINES = (TranscriptLine(61.4, "multumim red bull pentru"), TranscriptLine(64.0, "sustinere"))


def findings(post: IngestedPost) -> Findings:
    return Findings(
        post=post,
        transcript=Transcript(post.external_id, "captions", "ro", LINES),
        chunks=[Chunk(60, 90, LINES)],
        text=[Detection("Red Bull", "energy_drinks", 0.9, "Vlog la mare cu Red Bull #ad [#ad]")],
        audio=[AudioHit("Red Bull", "energy_drinks", True, "multumim red bull", 61, 0.9)],
        sheet=None,
        visual=None,
        visual_findings=[],
    )


def write(conn: sqlite3.Connection, org_id: int, creator_id: int, f: Findings) -> int:
    brands = org_brands(conn, org_id, load_brand_terms())
    return write_roster_post(
        conn, org_id, creator_id, f, brands, load_disclosure_terms(), None, None
    )


def _ledger(conn: sqlite3.Connection) -> list[tuple[int, str, str]]:
    return [
        (r["id"], r["brand"], r["detector"])
        for r in conn.execute("SELECT * FROM brand_exposures ORDER BY id")
    ]


def _count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_find_roster_creator(conn: sqlite3.Connection, org: Organization) -> None:
    cid = roster(conn, org.id)
    assert find_roster_creator(conn, org.id, channel_id="UC1") == cid
    assert find_roster_creator(conn, org.id, tiktok_handle="@Mara.Stan") == cid
    assert find_roster_creator(conn, org.id, tiktok_handle="mara.stan") == cid
    assert find_roster_creator(conn, org.id, channel_id="UC2") is None
    assert find_roster_creator(conn, org.id) is None

    other = create_org(conn, "Other Org")
    assert find_roster_creator(conn, other.id, channel_id="UC1") is None

    conn.execute("UPDATE creators SET is_roster = 0 WHERE id = ?", (cid,))
    conn.commit()
    assert find_roster_creator(conn, org.id, channel_id="UC1") is None


def test_write_roster_post_writes_ledger(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    cid = roster(conn, org.id)
    item_id = write(conn, org.id, cid, findings(video()))
    rows = conn.execute(
        "SELECT brand, detector, creator_id FROM brand_exposures WHERE content_item_id = ?",
        (item_id,),
    ).fetchall()
    assert {(r["brand"], r["detector"]) for r in rows} == {
        ("Red Bull", DETECTOR),
        ("Red Bull", AUDIO_DETECTOR),
    }
    assert all(r["creator_id"] == cid for r in rows)


def test_write_twice_no_duplicates(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    cid = roster(conn, org.id)
    f = findings(video())
    first_id = write(conn, org.id, cid, f)
    first = _ledger(conn)
    assert write(conn, org.id, cid, f) == first_id
    assert _ledger(conn) == first
    assert _count(conn, "content_items") == 1


def test_undated_post_keeps_rows(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    cid = roster(conn, org.id)
    item_id = write(conn, org.id, cid, findings(video()))
    before = _ledger(conn)
    assert before

    undated = findings(video(posted_at=None))
    undated.audio = []  # what would prune the audio row if it were written
    undated.text = []
    assert write(conn, org.id, cid, undated) == item_id
    assert _ledger(conn) == before

    undated.audio = findings(video()).audio
    result = save_analysis(conn, org.id, URL, undated, cid, item_id, MEDIA)
    assert [m.brand for m in result.audio_mentions] == ["Red Bull"]


def test_save_analysis_non_roster(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_sponsors(conn, org.id)
    other = roster(conn, org.id)
    upsert_content_items(conn, other, [video()])
    exposures, items = _count(conn, "brand_exposures"), _count(conn, "content_items")

    f = findings(video())
    f.visual_findings = [
        VisualFinding(
            brand="Red Bull", tile_index=4, kind="product", description="can", confidence=0.8
        )
    ]

    f.sheet = ContactSheet("media/sheets/tiktok-x.png", [], [])
    result = save_analysis(conn, org.id, URL, f, None, None, MEDIA)
    assert result.exposures == []
    assert result.platform == "youtube"
    assert result.title == "Vlog la mare cu Red Bull #ad"
    assert [(c.start_sec, c.text) for c in result.transcript] == [
        (60, "multumim red bull pentru sustinere")
    ]
    assert [t.brand for t in result.text_detections] == ["Red Bull"]
    assert [v.brand for v in result.visual_detections] == ["Red Bull"]
    assert result.contact_sheet_url == MEDIA + "media/sheets/tiktok-x.png"
    assert result.contact_sheet_url.startswith(MEDIA)
    assert _count(conn, "brand_exposures") == exposures
    assert _count(conn, "content_items") == items
    assert load_analysis(conn, result.id) == result
    assert load_analysis(conn, result.id + 99) is None


def test_save_analysis_roster_lists_post_exposures(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    cid = roster(conn, org.id)
    f = findings(video())
    item_id = write(conn, org.id, cid, f)
    first = save_analysis(conn, org.id, URL, f, cid, item_id, MEDIA)
    second = save_analysis(conn, org.id, URL, f, cid, item_id, MEDIA)
    assert {e.brand for e in first.exposures} == {"Red Bull"}
    assert len(first.exposures) == 2
    assert all(e.content_item_id == item_id for e in first.exposures)
    assert second.id != first.id
    assert _count(conn, "url_analyses") == 2


def test_save_analysis_stores_the_poster(conn: sqlite3.Connection, org: Organization) -> None:
    post = video()
    poster = Poster(name="Vlad", channel_id="UC9", post=post)
    saved = save_analysis(conn, org.id, URL, Findings(post=post), None, None, MEDIA, poster=poster)
    assert load_poster(conn, saved.id) == poster


def test_an_analysis_without_poster_loads_none(conn: sqlite3.Connection, org: Organization) -> None:
    saved = save_analysis(conn, org.id, URL, Findings(post=video()), None, None, MEDIA)
    assert load_poster(conn, saved.id) is None
