"""On-demand indexing of a creator added from the app (#52): posts, metrics and Layer 1, run in
the background after the request that added it has answered."""

from collections.abc import Sequence
from dataclasses import dataclass

import httpx2

from app.services.youtube import YouTubeClient


@dataclass(frozen=True)
class IndexDeps:
    """What a background run needs from outside: the YouTube client (None without a key), the
    Apify token and an HTTP client for TikTok and cover downloads (None = a default one)."""

    youtube: YouTubeClient | None
    tiktok_token: str | None
    http: httpx2.Client | None = None


def index_creators(org_id: int, creator_ids: Sequence[int], deps: IndexDeps) -> None:
    """Indexes the creators one after another."""
