from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
# Built from parts so this file does not contain the names it looks for.
NEEDLES = ("search" + ".list", "/search" + "?")


def test_no_search_list() -> None:
    """The YouTube search endpoint costs 100 quota units a call: nothing may use it."""
    offenders = [
        str(path)
        for path in BACKEND.rglob("*.py")
        if ".venv" not in path.parts and any(n in path.read_text(encoding="utf-8") for n in NEEDLES)
    ]
    assert offenders == []
