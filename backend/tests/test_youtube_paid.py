import json
import shutil
from pathlib import Path

import pytest

from app.services.content import IngestedPost
from app.services.youtube_paid import apply_paid_flags, load_paid_flags, paid_import_path, paid_key

FIXTURE = Path(__file__).parent / "fixtures" / "youtube" / "paid_flags.json"


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))


def test_paid_key_normalizes_handle() -> None:
    assert paid_key("@AndreiBanuta.") == "andreibanuta"
    assert paid_key("@Nicole-Cherry") == "nicole-cherry"
    assert paid_key("@Majii_ro") == "majii_ro"
    assert paid_import_path("@TheoZeciu").name == "theozeciu.json"


def test_load_flags_from_file() -> None:
    path = paid_import_path("@TheoZeciu")
    path.parent.mkdir(parents=True)
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rows.append({"url": "https://www.youtube.com/watch?v=noid", "paidPromotion": True})
    path.write_text(json.dumps(rows), encoding="utf-8")
    flags = load_paid_flags("@TheoZeciu")
    assert flags == {
        "y6nj0hj8S0E": True,
        "s1EY6JvBF80": False,
        "mzCo2ZBNeIg": True,
        "F77A4dDVPDQ": False,
        "7kWRY2L0K34": False,
    }


def test_no_file_no_flags() -> None:
    assert load_paid_flags("@Nobody") == {}
    assert load_paid_flags(None) == {}


def test_apply_paid_flags() -> None:
    path = paid_import_path("theozeciu")
    path.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, path)
    posts = [
        IngestedPost(
            platform="youtube",
            external_id=vid,
            url=f"https://www.youtube.com/watch?v={vid}",
            posted_at=None,
            views=1,
            comments_count=None,
        )
        for vid in ("y6nj0hj8S0E", "s1EY6JvBF80", "unknown0000")
    ]
    flagged = apply_paid_flags(posts, load_paid_flags("theozeciu"))
    assert [p.is_sponsored for p in flagged] == [True, False, False]
