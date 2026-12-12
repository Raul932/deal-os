from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def test_no_search_list() -> None:
    """`search.list` costs 100 quota units a call: ingestion must never use it."""
    offenders = [
        str(path)
        for folder in ("app", "scripts")
        for path in (BACKEND / folder).rglob("*.py")
        if "search.list" in (text := path.read_text(encoding="utf-8")) or "/search?" in text
    ]
    assert offenders == []
