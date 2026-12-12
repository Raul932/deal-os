import sqlite3

import httpx2
import pytest

from app.config import SEED_DIR, data_dir
from app.models.schemas import CreatorCreate, Organization
from app.services.content import IngestedPost, upsert_content_items
from app.services.detection import BrandTerm, load_brand_terms, org_brands
from app.services.instagram_import import parse_items as instagram_parse_items
from app.services.ledger import detect_creator, redetect_org
from app.services.media import download_cover, frame_rel_path
from app.services.orgs import add_creator, create_org, import_sponsors_csv

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"


def make_creator_with_posts(
    conn: sqlite3.Connection, org_id: int, posts: list[IngestedPost], name: str = "Selly"
) -> int:
    creator, _ = add_creator(conn, org_id, CreatorCreate(name=name))
    upsert_content_items(conn, creator.id, posts)
    return creator.id


def seed_sponsors(conn: sqlite3.Connection, org_id: int) -> None:
    import_sponsors_csv(conn, org_id, (SEED_DIR / "brands.csv").read_text(encoding="utf-8"))


def tiktok_post(
    external_id: str = "t1",
    caption: str = "Comandă pe Glovo #ad",
    posted_at: str | None = "2026-12-01T10:00:00+00:00",
    cover: str | None = "https://cdn.example/cover1.jpg",
    is_sponsored: bool = False,
) -> IngestedPost:
    return IngestedPost(
        platform="tiktok",
        external_id=external_id,
        url=f"https://www.tiktok.com/@selly/video/{external_id}",
        caption=caption,
        posted_at=posted_at,
        views=1000,
        comments_count=10,
        cover_image_url=cover,
        is_sponsored=is_sponsored,
    )


def youtube_post(external_id: str = "y1", title: str = "Vlog cu eMAG #ad") -> IngestedPost:
    return IngestedPost(
        platform="youtube",
        external_id=external_id,
        url=f"https://www.youtube.com/watch?v={external_id}",
        title=title,
        posted_at="2026-11-20T10:00:00+00:00",
        views=5000,
        comments_count=50,
    )


def transport(
    status: int = 200, content_type: str = "image/jpeg"
) -> tuple[httpx2.Client, list[httpx2.Request]]:
    calls: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(status, content=JPEG, headers={"content-type": content_type})

    return httpx2.Client(transport=httpx2.MockTransport(handler)), calls


def _rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM brand_exposures ORDER BY id").fetchall()


def test_row_stores_evidence(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    post = tiktok_post()
    creator_id = make_creator_with_posts(conn, org.id, [post])
    http, calls = transport()
    report = detect_creator(conn, org.id, creator_id, http=http)

    [row] = _rows(conn)
    item_id = conn.execute("SELECT id FROM content_items").fetchone()["id"]
    assert row["creator_id"] == creator_id
    assert row["content_item_id"] == item_id
    assert (row["brand"], row["category"]) == ("Glovo", "food_delivery")
    assert row["exposure_type"] == "paid_ad"
    assert row["detector"] == "layer1_text"
    assert row["evidence_url"] == post.url
    assert "Glovo" in row["matched_text"]
    assert row["posted_at"] == post.posted_at
    assert row["confidence"] == 0.9
    assert row["evidence_frame_path"] == "media/frames/tiktok-t1.jpg"
    assert (data_dir() / row["evidence_frame_path"]).read_bytes() == JPEG
    assert len(calls) == 1
    assert (report.scanned, report.written, report.removed) == (1, 1, 0)
    assert [p.brand for p in report.paid] == ["Glovo"]
    assert report.paid[0].cover == row["evidence_frame_path"]


def test_never_stores_severity(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    posts = [
        tiktok_post("t1", "Glovo #ad", cover=None),
        tiktok_post("t2", "Lidl #ad", cover=None),
        youtube_post("y1"),
    ]
    creator_id = make_creator_with_posts(conn, org.id, posts)
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert len(_rows(conn)) == 3
    count = conn.execute(
        "SELECT COUNT(*) FROM brand_exposures WHERE severity IS NOT NULL"
    ).fetchone()[0]
    assert count == 0
    types = {r["exposure_type"] for r in _rows(conn)}
    assert types == {"paid_ad"}


def test_youtube_row_has_no_frame(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(conn, org.id, [youtube_post()])
    http, calls = transport()
    detect_creator(conn, org.id, creator_id, http=http)
    [row] = _rows(conn)
    assert row["brand"] == "eMAG"
    assert row["evidence_frame_path"] is None
    assert calls == []


def test_rerun_is_idempotent_and_prunes(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(
        conn, org.id, [tiktok_post(caption="Glovo și eMAG #ad", cover=None)]
    )
    first = detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert first.written == 2
    ids = {r["brand"]: r["id"] for r in _rows(conn)}

    again = detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert {r["brand"]: r["id"] for r in _rows(conn)} == ids
    assert again.removed == 0

    terms = [*load_brand_terms(), BrandTerm("eMAG", "eMAG #ad", "exclude")]
    brands = org_brands(conn, org.id, terms)
    report = detect_creator(conn, org.id, creator_id, brands=brands, http=transport()[0])
    rows = _rows(conn)
    assert [(r["brand"], r["id"]) for r in rows] == [("Glovo", ids["Glovo"])]
    assert report.removed == 1


@pytest.mark.parametrize(("status", "content_type"), [(403, "text/plain"), (200, "text/html")])
def test_cover_failure_still_writes(
    conn: sqlite3.Connection, org: Organization, status: int, content_type: str
) -> None:
    seed_sponsors(conn, org.id)
    post = tiktok_post()
    creator_id = make_creator_with_posts(conn, org.id, [post])
    report = detect_creator(conn, org.id, creator_id, http=transport(status, content_type)[0])
    [row] = _rows(conn)
    assert row["evidence_frame_path"] is None
    assert report.covers_missing == [post.url]
    assert not (data_dir() / "media" / "frames").exists() or not any(
        (data_dir() / "media" / "frames").iterdir()
    )


def test_existing_cover_not_refetched(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(conn, org.id, [tiktok_post()])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    http, calls = transport()
    detect_creator(conn, org.id, creator_id, http=http)
    assert calls == []
    assert _rows(conn)[0]["evidence_frame_path"] is not None


def test_demo_mode_never_downloads(
    conn: sqlite3.Connection, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(conn, org.id, [tiktok_post()])
    http, calls = transport()
    detect_creator(conn, org.id, creator_id, http=http)
    assert calls == []
    assert _rows(conn)[0]["evidence_frame_path"] is None


def test_brand_unknown_and_undated_are_reported(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    unknown = tiktok_post("t1", "Noul meu magazin preferat", cover=None, is_sponsored=True)
    undated = tiktok_post("t2", "Glovo #ad", posted_at=None, cover=None)
    creator_id = make_creator_with_posts(conn, org.id, [unknown, undated])
    report = detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert report.brand_unknown == [unknown.url]
    assert report.undated == [undated.url]
    assert _rows(conn) == []


def test_other_org_creator_raises(conn: sqlite3.Connection, org: Organization) -> None:
    creator_id = make_creator_with_posts(conn, org.id, [])
    other = create_org(conn, "Other Org")
    with pytest.raises(ValueError):
        detect_creator(conn, other.id, creator_id)


def test_detect_cli(conn: sqlite3.Connection, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import detect as detect_cli
    from scripts.seed_org import seed_demo_org

    seed_demo_org(conn)
    org_id = conn.execute("SELECT id FROM organizations").fetchone()["id"]
    selly = conn.execute(
        "SELECT id FROM creators WHERE org_id = ? AND name = 'Selly'", (org_id,)
    ).fetchone()["id"]
    post = youtube_post()
    upsert_content_items(conn, selly, [post])

    assert detect_cli.main(["Selly"]) == 0
    out = capsys.readouterr().out
    assert "Selly: scanned 1, written 1, removed 0" in out
    assert out.index("PAID") < out.index(post.url)
    assert "eMAG" in out

    assert detect_cli.main(["Nobody"]) == 2
    assert detect_cli.main(["--org", "no-such-org"]) == 2


def test_detect_cli_prints_emoji_on_a_cp1252_console(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from scripts import detect as detect_cli
    from scripts.seed_org import seed_demo_org

    seed_demo_org(conn)
    selly = conn.execute("SELECT id FROM creators WHERE name = 'Selly'").fetchone()["id"]
    upsert_content_items(conn, selly, [youtube_post(title="🎄 Crăciun cu eMAG #ad")])
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", console)
    assert detect_cli.main(["Selly"]) == 0
    console.flush()
    assert "🎄 Crăciun".encode() in raw.getvalue()


def test_cover_is_named_after_the_post_not_the_row_id() -> None:  # S1
    assert frame_rel_path("tiktok", "t1") == "media/frames/tiktok-t1.jpg"
    assert frame_rel_path("tiktok", "../x/y") == "media/frames/tiktok-___x_y.jpg"


def test_stale_cover_of_another_post_is_not_reused(conn: sqlite3.Connection) -> None:  # S1
    other = data_dir() / frame_rel_path("tiktok", "other")
    other.parent.mkdir(parents=True)
    other.write_bytes(b"old-post-image")
    http, calls = transport()
    rel = download_cover("tiktok", "t1", "https://cdn.example/c.jpg", http)
    assert rel == "media/frames/tiktok-t1.jpg"
    assert (data_dir() / rel).read_bytes() == JPEG
    assert len(calls) == 1


def test_malformed_cover_url_does_not_raise(conn: sqlite3.Connection) -> None:  # S2
    http, _ = transport()
    assert download_cover("tiktok", "t1", "http://example.com:badport/c.jpg", http) is None


def test_redetect_org_covers_every_creator_in_the_org_only(
    conn: sqlite3.Connection, org: Organization
) -> None:
    other = create_org(conn, "Other Org")
    make_creator_with_posts(conn, org.id, [youtube_post("y1")], name="A1")
    make_creator_with_posts(conn, org.id, [youtube_post("y2")], name="A2")
    make_creator_with_posts(conn, other.id, [youtube_post("y3")], name="B1")
    seed_sponsors(conn, org.id)
    reports = redetect_org(conn, org.id)
    assert [r.creator for r in reports] == ["A1", "A2"]
    assert all(r.written == 1 for r in reports)


def test_instagram_paid_partnership_with_coauthor_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    [post] = instagram_parse_items(
        [
            {
                "shortCode": "DdIG001",
                "url": "https://www.instagram.com/p/DdIG001/",
                "caption": "Outfit-ul all-black avea nevoie de culoare",
                "coauthors": ["pepsi"],
                "timestamp": "2026-09-15T14:39:55.000Z",
                "paidPartnershipLabel": True,
            }
        ]
    )
    creator_id = make_creator_with_posts(conn, org.id, [post])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert (row["brand"], row["exposure_type"]) == ("Pepsi", "paid_ad")
    assert row["evidence_url"] == "https://www.instagram.com/p/DdIG001/"


def test_instagram_paid_row_gets_screenshot(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    shot = data_dir() / "imports" / "chrome" / "instagram" / "screens" / "DdIG002.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNGfake")
    post = IngestedPost(
        platform="instagram",
        external_id="DdIG002",
        url="https://www.instagram.com/p/DdIG002/",
        caption="Pepsi cu zmeură",
        posted_at="2026-09-15T14:39:55.000Z",
        views=None,
        comments_count=3,
        is_sponsored=True,
    )
    creator_id = make_creator_with_posts(conn, org.id, [post])
    report = detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert row["evidence_frame_path"] == "media/frames/instagram-DdIG002.png"
    assert (data_dir() / row["evidence_frame_path"]).read_bytes() == b"\x89PNGfake"
    assert row["matched_text"].endswith("[Instagram paid partnership]")
    assert report.covers_missing == []
