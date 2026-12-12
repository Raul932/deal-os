import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
YOUTUBE = BACKEND / "app" / "services" / "youtube.py"
# Built from parts so this file does not contain the names it looks for.
NEEDLES = ("search" + ".list", "/search" + "?")


def test_search_endpoint_only_in_search_recent() -> None:
    """The YouTube search endpoint costs 100 quota units a call. Only
    `YouTubeClient.search_recent` may use it: Future Stars discovery needs it to find new
    creators, and `future_stars.discovery.youtube_max_searches` caps it per run."""
    offenders = [
        str(path)
        for path in BACKEND.rglob("*.py")
        if ".venv" not in path.parts and any(n in path.read_text(encoding="utf-8") for n in NEEDLES)
    ]
    assert offenders == []
    source = YOUTUBE.read_text(encoding="utf-8")
    calls = re.findall(r'self\._get\(\s*"search"', source)
    assert len(calls) == 1
    method = source.split("def search_recent(", 1)[1].split("\n    def ", 1)[0]
    assert re.search(r'self\._get\(\s*"search"', method)
