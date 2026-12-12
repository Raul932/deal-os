import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.services import cache
from app.services.youtube_analytics import AnalyticsClient, AnalyticsError, report_window

FIXTURES = Path(__file__).parent / "fixtures" / "youtube_analytics"
TOKEN = "ya29.SECRET"
START, END = date(2026, 9, 13), date(2026, 12, 11)


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Recorder:
    def __init__(self, override: Callable[[httpx2.Request], httpx2.Response] | None = None):
        self.requests: list[httpx2.Request] = []
        self.override = override

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.override:
            return self.override(request)
        params = request.url.params
        if request.url.path.endswith("/channels"):
            return httpx2.Response(200, json=_fixture("channels_mine.json"))
        if params.get("dimensions") == "ageGroup,gender":
            return httpx2.Response(200, json=_fixture("age_gender.json"))
        if params.get("dimensions") == "country":
            return httpx2.Response(200, json=_fixture("countries.json"))
        return httpx2.Response(404)

    def client(self) -> AnalyticsClient:
        return AnalyticsClient(TOKEN, httpx2.Client(transport=httpx2.MockTransport(self)))


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()


def test_my_channel_sends_mine_true_with_bearer() -> None:
    rec = Recorder()
    assert rec.client().my_channel() == ("UCtestchannel000000000001", "Selly Test Channel")
    request = rec.requests[0]
    assert request.url.params["mine"] == "true"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)


def test_my_channel_none_when_no_items() -> None:
    rec = Recorder(lambda r: httpx2.Response(200, json={"items": []}))
    assert rec.client().my_channel() is None


def test_age_gender_query() -> None:
    rec = Recorder()
    rows = rec.client().age_gender("UC1", START, END)
    params = rec.requests[0].url.params
    assert params["ids"] == "channel==UC1"
    assert params["metrics"] == "viewerPercentage"
    assert params["dimensions"] == "ageGroup,gender"
    assert params["startDate"] == "2026-09-13"
    assert params["endDate"] == "2026-12-11"
    assert rec.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert rows[0] == ("age18-24", "female", 22.5)
    assert len(rows) == 6


def test_countries_query() -> None:
    rec = Recorder()
    rows = rec.client().countries("UC1", START, END)
    params = rec.requests[0].url.params
    assert params["metrics"] == "views"
    assert params["dimensions"] == "country"
    assert params["sort"] == "-views"
    assert rows[0] == ("RO", 81234)


def test_reads_columns_by_name_not_position() -> None:
    body = {
        "columnHeaders": [{"name": "viewerPercentage"}, {"name": "gender"}, {"name": "ageGroup"}],
        "rows": [[40.0, "male", "age13-17"]],
    }
    rec = Recorder(lambda r: httpx2.Response(200, json=body))
    assert rec.client().age_gender("UC1", START, END) == [("age13-17", "male", 40.0)]


def test_reports_are_cached_without_the_token(tmp_path: Path) -> None:
    rec = Recorder()
    client = rec.client()
    first = client.age_gender("UC1", START, END)
    assert client.age_gender("UC1", START, END) == first
    assert len(rec.requests) == 1
    files = list((tmp_path / "cache" / "youtube_analytics").glob("*.json"))
    assert files
    assert all("SECRET" not in f.read_text(encoding="utf-8") for f in files)


def test_analytics_error_names_status_only() -> None:
    rec = Recorder(lambda r: httpx2.Response(403, json={"error": TOKEN}))
    with pytest.raises(AnalyticsError) as info:
        rec.client().age_gender("UC1", START, END)
    assert "SECRET" not in str(info.value)
    assert "403" in str(info.value)


def test_network_error_names_class_only() -> None:
    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(TOKEN)

    with pytest.raises(AnalyticsError) as info:
        Recorder(boom).client().my_channel()
    assert "SECRET" not in str(info.value)


def test_report_window() -> None:
    assert report_window(date(2026, 12, 12)) == (date(2026, 9, 13), date(2026, 12, 11))
