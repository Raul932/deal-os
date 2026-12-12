"""YouTube Analytics reports for the creator's own channel, through the OAuth access token.
Reports are cached to disk; the token is sent only as the `Authorization` header, so it is
never part of the cache key, a cache file or an error."""

from datetime import date, timedelta

import httpx2

from app.services.cache import JsonValue, as_dict, as_int, as_list, as_str, cached

REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
WINDOW_DAYS = 90


class AnalyticsError(RuntimeError):
    """A request failed. The message names the endpoint and status only."""


def report_window(today: date) -> tuple[date, date]:
    """The last 90 full days: Analytics data for today is not final yet."""
    return today - timedelta(days=WINDOW_DAYS), today - timedelta(days=1)


class AnalyticsClient:
    def __init__(self, access_token: str, http: httpx2.Client, *, refresh: bool = False) -> None:
        self._token = access_token
        self._http = http
        self._refresh = refresh

    def _get(self, url: str, name: str, params: dict[str, str]) -> dict[str, JsonValue]:
        try:
            response = self._http.get(
                url, params=params, headers={"Authorization": f"Bearer {self._token}"}
            )
        except httpx2.HTTPError as error:
            raise AnalyticsError(f"{name} request failed: {type(error).__name__}") from None
        if response.status_code >= 300:
            raise AnalyticsError(f"{name} returned {response.status_code}")
        try:
            return as_dict(response.json())
        except ValueError:
            raise AnalyticsError(f"{name} returned a body that is not JSON") from None

    def _report(self, params: dict[str, str]) -> list[dict[str, JsonValue]]:
        """Each report row as a dict keyed by column name."""
        request: dict[str, JsonValue] = {"endpoint": "reports", "params": dict(params)}
        body = as_dict(
            cached(
                "youtube_analytics",
                request,
                lambda: self._get(REPORTS_URL, "reports", params),
                refresh=self._refresh,
            )
        )
        names = [as_str(as_dict(h).get("name")) for h in as_list(body.get("columnHeaders"))]
        rows: list[dict[str, JsonValue]] = []
        for row in as_list(body.get("rows")):
            values = as_list(row)
            rows.append({n: v for n, v in zip(names, values, strict=False) if n})
        return rows

    def my_channel(self) -> tuple[str, str] | None:
        """The signed-in user's channel as (id, title). Not cached: it identifies the account."""
        body = self._get(CHANNELS_URL, "channels", {"part": "id,snippet", "mine": "true"})
        items = as_list(body.get("items"))
        if not items:
            return None
        item = as_dict(items[0])
        channel_id = as_str(item.get("id"))
        if channel_id is None:
            return None
        return channel_id, as_str(as_dict(item.get("snippet")).get("title")) or channel_id

    def age_gender(self, channel_id: str, start: date, end: date) -> list[tuple[str, str, float]]:
        rows = self._report(
            {
                "ids": f"channel=={channel_id}",
                "metrics": "viewerPercentage",
                "dimensions": "ageGroup,gender",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
            }
        )
        out: list[tuple[str, str, float]] = []
        for row in rows:
            age = as_str(row.get("ageGroup"))
            gender = as_str(row.get("gender"))
            share = row.get("viewerPercentage")
            if age and gender and isinstance(share, (int, float)) and not isinstance(share, bool):
                out.append((age, gender, float(share)))
        return out

    def countries(self, channel_id: str, start: date, end: date) -> list[tuple[str, int]]:
        rows = self._report(
            {
                "ids": f"channel=={channel_id}",
                "metrics": "views",
                "dimensions": "country",
                "sort": "-views",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
            }
        )
        out: list[tuple[str, int]] = []
        for row in rows:
            country = as_str(row.get("country"))
            views = as_int(row.get("views"))
            if country and views is not None:
                out.append((country, views))
        return out
