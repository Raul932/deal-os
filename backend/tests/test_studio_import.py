"""Studio export parsing. The `*_empty.csv` fixtures are real exports (a channel with 0 views);
every data row below is SYNTHETIC, appended to the real header line."""

from pathlib import Path

import pytest

from app.services.studio_import import StudioImportError, parse_studio_exports

FIXTURES = Path(__file__).parent / "fixtures" / "studio"


def real(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def with_rows(name: str, *rows: str) -> str:
    return real(name).rstrip("\r\n") + "\n" + "\n".join(rows) + "\n"


AGE = with_rows(
    "age_empty.csv",
    "Total,100,0:03:00,40,100",
    "13-17,10,0:02:00,30,10",
    "18-24 years,30.0,0:03:00,40,30",
    "25–34 years,40%,0:03:00,40,40",
    "65+,20,0:03:00,40,20",
)
GENDER = with_rows(
    "gender_empty.csv", "Female,60,0:03:00,40,60", "Male,30,0:03:00,40,30", "Other (x),10,0,0,10"
)
GEO = with_rows(
    "geography_empty.csv",
    "Total,1000,17,0:03:00",
    "Romania,600,10,0:03:00",
    "DE,300,5,0:03:00",
    "Italy,100,2,0:03:00",
)


def test_parses_the_three_exports() -> None:
    audience = parse_studio_exports([AGE, GENDER, GEO])
    assert audience.source == "verified"
    assert audience.verified_via == "import"
    assert audience.age_band_shares == pytest.approx(
        {"13-17": 0.1, "18-24": 0.3, "25-34": 0.4, "35+": 0.2}
    )
    assert audience.gender_shares == pytest.approx({"female": 0.6, "male": 0.3, "other_(x)": 0.1})
    assert audience.country_shares == pytest.approx({"RO": 0.6, "DE": 0.3, "IT": 0.1})


def test_age_export_alone_is_enough() -> None:
    audience = parse_studio_exports([AGE])
    assert audience.country_shares == {}
    assert audience.gender_shares is None
    assert sum(audience.age_band_shares.values()) == pytest.approx(1.0)


def test_age_labels_and_decimal_comma() -> None:
    text = with_rows("age_empty.csv", 'age18-24,"45,2%"', "age25-34,54.8")
    audience = parse_studio_exports([text])
    assert audience.age_band_shares["18-24"] == pytest.approx(0.452)


def test_missing_age_export_fails() -> None:
    with pytest.raises(StudioImportError, match="No Viewer age export"):
        parse_studio_exports([GENDER, GEO])


def test_unknown_header_fails() -> None:
    with pytest.raises(StudioImportError, match="Viewer age.*Viewer gender.*Geography"):
        parse_studio_exports([AGE, "Traffic source,Views\nSearch,5\n"])


def test_unknown_country_goes_into_other() -> None:
    geo = with_rows(
        "geography_empty.csv",
        "Ireland,300,5,0:01:00",
        "Netherlands,100,2,0:01:00",
        "Atlantis,100,1,0:01:00",
    )
    audience = parse_studio_exports([AGE, geo])
    assert audience.country_shares == pytest.approx({"IE": 0.6, "NL": 0.2, "OTHER": 0.2})


def test_view_counts_with_thousands_separators() -> None:
    geo = with_rows("geography_empty.csv", 'Romania,"12,345",1,0:01:00', "Italy,900,1,0:01:00")
    audience = parse_studio_exports([AGE, geo])
    assert audience.country_shares == pytest.approx({"RO": 12345 / 13245, "IT": 900 / 13245})


def test_bom_and_total_row_are_ignored() -> None:
    assert parse_studio_exports(["\ufeff" + AGE]) == parse_studio_exports([AGE])


def test_real_empty_age_export_is_an_error_not_a_crash() -> None:
    with pytest.raises(StudioImportError, match="age export has no data rows"):
        parse_studio_exports([real("age_empty.csv")])


def test_real_empty_geography_gives_no_countries() -> None:
    audience = parse_studio_exports([AGE, real("geography_empty.csv")])
    assert audience.country_shares == {}


def test_real_empty_gender_gives_no_genders() -> None:
    audience = parse_studio_exports([AGE, real("gender_empty.csv")])
    assert not audience.gender_shares
