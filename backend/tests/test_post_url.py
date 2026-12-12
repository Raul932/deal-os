import pytest

from app.services.post_url import UnsupportedUrlError, parse_post_url

MESSAGE = "Paste a YouTube or TikTok video link"


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
        "https://youtu.be/dQw4w9WgXcQ?t=42",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1",
        "https://youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "youtube.com/watch?v=dQw4w9WgXcQ",
        "  https://www.youtube.com/watch?v=dQw4w9WgXcQ  ",
    ],
)
def test_youtube_forms_give_one_id(raw: str) -> None:
    target = parse_post_url(raw)
    assert target.platform == "youtube"
    assert target.video_id == "dQw4w9WgXcQ"
    assert target.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert target.handle is None


def test_tiktok_forms() -> None:
    full = parse_post_url("https://www.tiktok.com/@Mara.Stan/video/7312345678901234567?lang=ro")
    assert full.platform == "tiktok"
    assert full.handle == "mara.stan"
    assert full.video_id == "7312345678901234567"
    assert full.url == "https://www.tiktok.com/@Mara.Stan/video/7312345678901234567?lang=ro"

    short = parse_post_url("https://vm.tiktok.com/ZMabc123/")
    assert short.platform == "tiktok"
    assert short.video_id is None and short.handle is None
    assert short.url == "https://vm.tiktok.com/ZMabc123/"

    assert parse_post_url("https://vt.tiktok.com/ZSxyz/").platform == "tiktok"
    assert parse_post_url("m.tiktok.com/@x/video/1").video_id == "1"


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.youtube.com/@mkbhd",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/watch",
        "https://youtu.be/",
        "https://www.tiktok.com/@mara.stan",
        "https://www.tiktok.com/@mara.stan/video/abc",
        "https://vm.tiktok.com/",
        "https://www.instagram.com/p/abc/",
        "https://evil.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://notyoutube.com/watch?v=dQw4w9WgXcQ",
        "ftp://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "not a url",
        "",
    ],
)
def test_rejects_non_video_links(raw: str) -> None:
    with pytest.raises(UnsupportedUrlError) as error:
        parse_post_url(raw)
    assert str(error.value) == MESSAGE


def test_tiktok_url_without_a_scheme_gets_https() -> None:
    full = parse_post_url("tiktok.com/@mara/video/123")
    assert full.url == "https://tiktok.com/@mara/video/123"
    short = parse_post_url(" vm.tiktok.com/ZMabc/ ")
    assert short.url == "https://vm.tiktok.com/ZMabc/"
