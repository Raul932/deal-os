import sqlite3

import pytest

from app.models.schemas import CreatorCreate, Organization
from app.services.audience import under18_share
from app.services.creators import parse_audience
from app.services.orgs import add_creator
from app.services.verified_audience import age_band, audience_from_reports, save_verified_audience


@pytest.mark.parametrize(
    ("label", "band"),
    [
        ("age13-17", "13-17"),
        ("age18-24", "18-24"),
        ("age25-34", "25-34"),
        ("age35-44", "35+"),
        ("age45-54", "35+"),
        ("age55-64", "35+"),
        ("age65-", "35+"),
        ("65+", "35+"),
        ("13–17", "13-17"),
        ("Total", None),
    ],
)
def test_age_band_maps_youtube_and_studio_labels(label: str, band: str | None) -> None:
    assert age_band(label) == band


def test_audience_from_reports_sums_bands_and_genders() -> None:
    audience = audience_from_reports(
        [
            ("age13-17", "female", 10.0),
            ("age13-17", "male", 5.0),
            ("age18-24", "female", 30.0),
            ("age18-24", "male", 25.0),
            ("age35-44", "male", 20.0),
            ("age65-", "female", 10.0),
        ],
        [("RO", 600), ("de", 300), ("ZZ", 100)],
        "oauth",
    )
    assert audience is not None
    assert audience.age_band_shares == pytest.approx({"13-17": 0.15, "18-24": 0.55, "35+": 0.30})
    assert audience.gender_shares == pytest.approx({"female": 0.5, "male": 0.5})
    assert audience.country_shares == pytest.approx({"RO": 0.6, "DE": 0.3, "ZZ": 0.1})
    assert audience.source == "verified"
    assert audience.verified_via == "oauth"
    assert audience.language_mix == {}


def test_a_withheld_13_17_band_is_unknown_not_zero() -> None:
    audience = audience_from_reports(
        [("age18-24", "female", 60.0), ("age25-34", "male", 40.0)], [], "oauth"
    )
    assert audience is not None
    assert "13-17" not in audience.age_band_shares
    assert under18_share(audience) is None


def test_all_zero_age_rows_are_no_data() -> None:
    assert audience_from_reports([("age18-24", "female", 0.0)], [("RO", 5)], "oauth") is None


def test_audience_from_reports_without_age_rows_is_none() -> None:
    assert audience_from_reports([], [("RO", 10)], "oauth") is None


def test_save_verified_audience_marks_the_creator(
    conn: sqlite3.Connection, org: Organization
) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name="Selly"))
    audience = audience_from_reports([("age18-24", "female", 4.0)], [("RO", 1)], "import")
    assert audience is not None
    save_verified_audience(conn, creator.id, audience)
    conn.commit()
    row = conn.execute("SELECT * FROM creators WHERE id = ?", (creator.id,)).fetchone()
    assert row["audience_source"] == "verified"
    assert parse_audience(row["verified_audience_json"], "verified") == audience
