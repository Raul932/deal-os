import pytest

from app.services.countries import country_code


@pytest.mark.parametrize(
    ("label", "code"),
    [
        ("Romania", "RO"),
        ("  united KINGDOM ", "GB"),
        ("Ireland", "IE"),
        ("Netherlands", "NL"),
        ("Türkiye", "TR"),
        ("Czech Republic", "CZ"),
        ("Bosnia & Herzegovina", "BA"),
        ("de", "DE"),
        ("Atlantis", "OTHER"),
        ("", "OTHER"),
    ],
)
def test_country_code(label: str, code: str) -> None:
    assert country_code(label) == code
