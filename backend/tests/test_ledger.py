import sqlite3
import subprocess
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import httpx2
import pytest
from PIL import Image

from app.config import SEED_DIR, data_dir
from app.models.schemas import CreatorCreate, Organization
from app.services import contact_sheet
from app.services.cache import JsonValue
from app.services.content import IngestedPost, upsert_content_items
from app.services.creators import active_cooldowns, list_exposures
from app.services.detection import BrandTerm, load_brand_terms, org_brands
from app.services.instagram_import import parse_items as instagram_parse_items
from app.services.ledger import detect_creator, detect_visual_creator, redetect_org
from app.services.llm import LlmError
from app.services.media import download_cover, frame_rel_path
from app.services.orgs import add_creator, create_org, import_sponsors_csv
from app.services.severity import AskingBrand, severity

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


# --- Layer 3, visual ---------------------------------------------------------------------

COKE_TILE_4 = (
    '{"items":[{"brand":"Coca-Cola","tile_index":4,"kind":"logo",'
    '"description":"red can on the table","confidence":0.9}]}'
)
NOTHING = '{"items":[]}'


class FakeVision:
    """Answers per post (found in the user text), and records which posts it was asked."""

    def __init__(self, answers: dict[str, str | Exception]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake-vision"

    def generate_vision(
        self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]
    ) -> str:
        assert len(images) == 1 and images[0].startswith(b"\x89PNG")
        external_id = user.split()[2].rstrip(".")
        self.asked.append(external_id)
        answer = self.answers[external_id]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeTools:
    """yt-dlp writes a file (unless the URL is in `broken`), ffprobe says 90 s, ffmpeg writes
    a solid JPEG."""

    def __init__(self, broken: tuple[str, ...] = ()) -> None:
        self.broken = broken
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(args))
        if "--dump-single-json" in args:
            return subprocess.CompletedProcess(list(args), 0, b"{}", b"")
        if "yt_dlp" in args:
            if args[-1] in self.broken:
                return subprocess.CompletedProcess(list(args), 1, b"", b"ERROR: slideshow")
            Path(args[args.index("-o") + 1]).write_bytes(b"mp4")
        elif "-frames:v" in args:
            Image.new("RGB", (72, 128), (200, 30, 30)).save(args[-1], "JPEG")
        else:
            return subprocess.CompletedProcess(list(args), 0, b"video\naudio\n90\n", b"")
        return subprocess.CompletedProcess(list(args), 0, b"", b"")


def no_tools(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    raise AssertionError(f"a tool ran: {args[:3]}")


@pytest.fixture
def tools_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def which(name: str) -> str:
        return f"/bin/{name}"

    monkeypatch.setattr(contact_sheet.shutil, "which", which)


def _visual_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM brand_exposures WHERE detector = 'layer3_visual' ORDER BY id"
    ).fetchall()


@pytest.mark.usefixtures("tools_on_path")
def test_visual_rows_written_with_frame_and_timestamp(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    cid = make_creator_with_posts(conn, org.id, [tiktok_post("t1", caption="vlog")])
    report = detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=FakeTools()
    )
    (row,) = _visual_rows(conn)
    assert row["exposure_type"] == "organic_visual"
    assert row["brand"] == "Coca-Cola"
    assert row["category"] == "soft_drinks"
    assert row["timestamp_sec"] == 45
    assert row["evidence_frame_path"] == "media/sheets/tiktok-t1/frame_4.jpg"
    assert row["evidence_url"] == "https://www.tiktok.com/@selly/video/t1"
    assert row["posted_at"] == "2026-12-01T10:00:00+00:00"
    assert row["confidence"] == 0.9
    assert (data_dir() / row["evidence_frame_path"]).is_file()
    (sheet,) = conn.execute("SELECT contact_sheet_path FROM content_items").fetchall()
    assert sheet["contact_sheet_path"] == "media/sheets/tiktok-t1.png"
    assert (data_dir() / "media/tiktok/tiktok-t1.mp4").is_file()
    assert (report.scanned, report.sheets, report.written, report.removed) == (1, 1, 1, 0)
    assert report.rows[0].frame == "media/sheets/tiktok-t1/frame_4.jpg"
    assert report.rows[0].timestamp_sec == 45


@pytest.mark.usefixtures("tools_on_path")
def test_rerun_uses_existing_sheet_without_video_or_tools(  # Review Focus 1
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    cid = make_creator_with_posts(conn, org.id, [tiktok_post("t1", caption="vlog")])
    detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=FakeTools()
    )
    (data_dir() / "media/tiktok/tiktok-t1.mp4").unlink()
    conn.execute("DELETE FROM brand_exposures")
    conn.commit()
    report = detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=no_tools
    )
    assert report.written == 1 and report.failed == []
    assert len(_visual_rows(conn)) == 1


@pytest.mark.usefixtures("tools_on_path")
def test_download_failure_is_reported_and_others_continue(  # Review Focus 2
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    posts = [tiktok_post("t1", caption="vlog"), tiktok_post("t2", caption="slides")]
    cid = make_creator_with_posts(conn, org.id, posts)
    broken = "https://www.tiktok.com/@selly/video/t2"
    vision = FakeVision({"t1": COKE_TILE_4})
    report = detect_visual_creator(conn, org.id, cid, client=vision, run=FakeTools((broken,)))
    assert report.failed == [(broken, "video download failed")]
    assert vision.asked == ["t1"]
    assert len(_visual_rows(conn)) == 1


@pytest.mark.usefixtures("tools_on_path")
def test_rerun_prunes_only_layer3_rows(  # Review Focus 4
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    post = tiktok_post("t1", caption="Comandă pe Glovo #ad", cover=None)
    cid = make_creator_with_posts(conn, org.id, [post])
    detect_creator(conn, org.id, cid)
    detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=FakeTools()
    )
    assert len(_rows(conn)) == 2
    report = detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": NOTHING}), run=no_tools, refresh=True
    )
    assert report.removed == 1
    assert [(r["brand"], r["detector"]) for r in _rows(conn)] == [("Glovo", "layer1_text")]


@pytest.mark.usefixtures("tools_on_path")
def test_llm_error_keeps_existing_rows_and_reports(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    cid = make_creator_with_posts(conn, org.id, [tiktok_post("t1", caption="vlog")])
    detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=FakeTools()
    )
    failing = FakeVision({"t1": LlmError("Gemini returned 500")})
    report = detect_visual_creator(conn, org.id, cid, client=failing, run=no_tools, refresh=True)
    assert report.failed == [("https://www.tiktok.com/@selly/video/t1", "Gemini returned 500")]
    assert len(_visual_rows(conn)) == 1


@pytest.mark.usefixtures("tools_on_path")
def test_youtube_and_undated_posts_skipped(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    posts = [youtube_post("y1"), tiktok_post("t9", caption="x", posted_at=None)]
    cid = make_creator_with_posts(conn, org.id, posts)
    vision = FakeVision({})
    report = detect_visual_creator(conn, org.id, cid, client=vision, run=no_tools)
    assert report.scanned == 0 and vision.asked == [] and _visual_rows(conn) == []


def test_visual_other_org_creator_raises(conn: sqlite3.Connection, org: Organization) -> None:
    other = create_org(conn, "Other Org")
    cid = make_creator_with_posts(conn, other.id, [tiktok_post("t1")])
    with pytest.raises(ValueError):
        detect_visual_creator(conn, org.id, cid, client=FakeVision({}), run=no_tools)


@pytest.mark.usefixtures("tools_on_path")
def test_any_sheet_error_is_reported_and_others_continue(  # I3
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    posts = [tiktok_post("t1", caption="vlog"), tiktok_post("t2", caption="hangs")]
    cid = make_creator_with_posts(conn, org.id, posts)
    hung = "t2"
    tools = FakeTools()

    def run(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        if "-frames:v" not in args and "yt_dlp" not in args and args[-1].endswith("tiktok-t2.mp4"):
            raise subprocess.TimeoutExpired(list(args), 300)
        return tools(args)

    vision = FakeVision({"t1": COKE_TILE_4})
    report = detect_visual_creator(conn, org.id, cid, client=vision, run=run)
    assert [u for u, _ in report.failed] == [f"https://www.tiktok.com/@selly/video/{hung}"]
    assert "TimeoutExpired" in report.failed[0][1]
    assert vision.asked == ["t1"] and len(_visual_rows(conn)) == 1


@pytest.mark.usefixtures("tools_on_path")
def test_too_large_video_is_reported_with_its_reason(
    conn: sqlite3.Connection, org: Organization
) -> None:  # S3
    seed_sponsors(conn, org.id)
    cid = make_creator_with_posts(conn, org.id, [tiktok_post("t1", caption="live replay")])

    def run(args: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
        assert "--dump-single-json" in args, "a rejected video must not be downloaded"
        return subprocess.CompletedProcess(list(args), 0, b'{"duration": 7200}', b"")

    report = detect_visual_creator(conn, org.id, cid, client=FakeVision({}), run=run)
    assert "too long" in report.failed[0][1]
    again = detect_visual_creator(conn, org.id, cid, client=FakeVision({}), run=no_tools)
    assert "too long" in again.failed[0][1]


def _instagram(code: str, caption: str, **extra: JsonValue) -> IngestedPost:
    [post] = instagram_parse_items(
        [
            {
                "shortCode": code,
                "url": f"https://www.instagram.com/p/{code}/",
                "caption": caption,
                "timestamp": "2026-09-15T14:39:55.000Z",
                **extra,
            }
        ]
    )
    return post


def test_out_of_catalog_paid_ad(conn: sqlite3.Connection, org: Organization) -> None:  # I1
    seed_sponsors(conn, org.id)
    post = _instagram(
        "DdIG020", "Super colaborare", coauthors=["somebrandro"], paidPartnershipLabel=True
    )
    creator_id = make_creator_with_posts(conn, org.id, [post])
    report = detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert (row["brand"], row["exposure_type"], row["in_catalog"]) == (
        "somebrandro",
        "paid_ad",
        0,
    )
    assert row["category"] == "uncategorized"
    assert row["evidence_url"] == post.url
    assert report.brand_unknown == []
    assert [p.brand for p in report.paid] == ["somebrandro"]


def test_out_of_catalog_row_never_raises_a_severity(
    conn: sqlite3.Connection, org: Organization
) -> None:  # I1
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(
        conn,
        org.id,
        [_instagram("DdIG021", "Salut @coca_cola_fan #ad", coauthors=["Coca_Cola_Fan"])],
    )
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert row["in_catalog"] == 0
    assert active_cooldowns(conn, org.id, creator_id, date(2026, 9, 20)) == []
    [exposure] = list_exposures(conn, org.id, creator_id, "http://x/")
    assert exposure.in_catalog is False
    asking = AskingBrand("Pepsi", (), (exposure.brand,), 60, ())
    assert severity(exposure, asking, date(2026, 9, 20)) is None


def test_catalog_brand_row_is_in_catalog(conn: sqlite3.Connection, org: Organization) -> None:
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(conn, org.id, [youtube_post("y9")])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert row["in_catalog"] == 1


def test_undisclosed_post_with_a_tag_gives_nothing(
    conn: sqlite3.Connection, org: Organization
) -> None:
    creator_id = make_creator_with_posts(
        conn, org.id, [_instagram("DdIG022", "Cu prietenii", coauthors=["somebrandro"])]
    )
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert _rows(conn) == []


def test_sponsored_without_a_tag_is_brand_unknown(
    conn: sqlite3.Connection, org: Organization
) -> None:
    creator_id = make_creator_with_posts(
        conn, org.id, [_instagram("DdIG023", "Fara tag", paidPartnershipLabel=True)]
    )
    report = detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert _rows(conn) == []
    assert report.brand_unknown == ["https://www.instagram.com/p/DdIG023/"]


def test_instagram_paid_without_screenshot_has_no_image(  # I5
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    post = _instagram("DdIG024", "Pepsi cu zmeură", paidPartnershipLabel=True)
    creator_id = make_creator_with_posts(conn, org.id, [post])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert row["evidence_frame_path"] is None
    [exposure] = list_exposures(conn, org.id, creator_id, "http://x/")
    assert exposure.evidence_frame_url is None
    assert exposure.evidence_url == post.url


def test_stored_screenshot_survives_a_run_without_imports(  # S3
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    creator_id = make_creator_with_posts(conn, org.id, [tiktok_post("t3", "Pepsi #ad")])
    shot = data_dir() / "imports" / "chrome" / "tiktok" / "screens" / "t3.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNGfake")
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert _rows(conn)[0]["evidence_frame_path"] == "media/frames/tiktok-t3.png"
    shot.unlink()  # a laptop after pnpm data:pull has no imports folder
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    assert _rows(conn)[0]["evidence_frame_path"] == "media/frames/tiktok-t3.png"


# --- Stories (#114) ----------------------------------------------------------------------


def test_tiktok_story_for_unknown_brand_is_detected() -> None:
    from app.services.detection import detect_unknown_brand, load_disclosure_terms

    text = "@brandx\nPaid partnership with brandx"
    terms = load_disclosure_terms()
    found = detect_unknown_brand(text, True, terms, "tiktok", is_story=True)
    assert found is not None and found.brand == "brandx"
    assert detect_unknown_brand(text, True, terms, "tiktok", is_story=False) is None


def test_story_exposure_has_screenshot_and_flag(
    conn: sqlite3.Connection, org: Organization
) -> None:
    seed_sponsors(conn, org.id)
    shot = data_dir() / "imports" / "chrome" / "instagram" / "screens" / "story-777.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNGstory")
    post = IngestedPost(
        platform="instagram",
        external_id="story-777",
        url="https://www.instagram.com/stories/x/777/",
        caption="@lidlromania\nPaid partnership with lidlromania",
        posted_at="2026-12-11T18:20:00+02:00",
        views=None,
        comments_count=None,
        is_sponsored=True,
        is_story=True,
    )
    creator_id = make_creator_with_posts(conn, org.id, [post])
    detect_creator(conn, org.id, creator_id, http=transport()[0])
    [row] = _rows(conn)
    assert row["brand"] == "Lidl"
    assert row["evidence_frame_path"] == "media/frames/instagram-story-777.png"
    [exposure] = list_exposures(conn, org.id, creator_id, "http://test/")
    assert exposure.is_story is True


def test_tiktok_story_tagging_the_creators_own_tiktok_is_not_a_brand(
    conn: sqlite3.Connection, org: Organization
) -> None:  # review I5
    seed_sponsors(conn, org.id)
    creator, _ = add_creator(
        conn,
        org.id,
        CreatorCreate(name="Gina", tiktok_handle="@gina.tt", instagram_handle="ginapistol"),
    )
    story = IngestedPost(
        platform="tiktok",
        external_id="tt-story-1",
        url="https://www.tiktok.com/@gina.tt/video/1",
        caption="Paid partnership @gina.tt #ad",
        posted_at="2026-12-11T18:20:00+02:00",
        views=None,
        comments_count=None,
        is_sponsored=True,
        is_story=True,
    )
    upsert_content_items(conn, creator.id, [story])
    detect_creator(conn, org.id, creator.id, http=transport()[0])
    assert _rows(conn) == []


@pytest.mark.usefixtures("tools_on_path")
def test_visual_layer_skips_stories_that_expire(
    conn: sqlite3.Connection, org: Organization
) -> None:  # review S2
    seed_sponsors(conn, org.id)
    story = tiktok_post("tt-story", caption="vlog").model_copy(update={"is_story": True})
    cid = make_creator_with_posts(conn, org.id, [story, tiktok_post("t1", caption="vlog")])
    tools = FakeTools()
    report = detect_visual_creator(
        conn, org.id, cid, client=FakeVision({"t1": COKE_TILE_4}), run=tools
    )
    assert (report.scanned, report.failed) == (1, [])
    assert not any("tt-story" in str(call) for call in tools.calls)
