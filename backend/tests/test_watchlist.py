from datetime import date

from app.services.watchlist import ChromeDiscoveryRow


def test_chrome_discovery_accepts_a_datetime_post_date() -> None:
    row = ChromeDiscoveryRow.model_validate(
        {
            "platform": "tiktok",
            "handle": "@someone",
            "brand": "eMAG",
            "post_url": "https://www.tiktok.com/@someone/video/1",
            "posted_at": "2026-12-03T10:00:00+00:00",
            "disclosure": "#ad",
        }
    )
    assert row.posted_at == date(2026, 12, 3)
