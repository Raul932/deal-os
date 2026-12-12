"""Turning YouTube Studio exports into a verified audience.

In Studio, Analytics > Advanced mode, export Viewer age, Viewer gender and Geography as CSV.
Each export is a zip whose inner file is `Table data.csv` (`Datele din tabel.csv` in the
Romanian UI); the headers are English either way. The row format was only confirmed from
empty exports (header and a `Total` row), so the parser is tolerant about labels and numbers.
"""

import csv
import io

from app.models.schemas import Audience
from app.services.verified_audience import age_band, audience_from_reports


class StudioImportError(ValueError):
    pass


_KINDS = ("Viewer age", "Viewer gender", "Geography")

COUNTRY_CODES = {
    "romania": "RO",
    "moldova": "MD",
    "italy": "IT",
    "spain": "ES",
    "germany": "DE",
    "united kingdom": "GB",
    "france": "FR",
    "united states": "US",
    "austria": "AT",
    "belgium": "BE",
}


def _number(text: str) -> float:
    """`45.2`, `45.2%` or a quoted `45,2`."""
    cleaned = text.strip().rstrip("%").strip().replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        raise StudioImportError(f"Not a number: {text!r}") from None


def _rows(text: str) -> tuple[str, list[tuple[str, float]]]:
    """The first header cell, and the (label, first value) of each non-Total row."""
    table = [row for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if row]
    if not table:
        raise StudioImportError("Empty export")
    kind = table[0][0].strip()
    rows = [
        (row[0].strip(), _number(row[1]))
        for row in table[1:]
        if len(row) > 1 and row[0].strip().lower() != "total"
    ]
    return kind, rows


def _country(label: str) -> str:
    if len(label) == 2 and label.isalpha():
        return label.upper()
    code = COUNTRY_CODES.get(label.lower())
    if code is None:
        raise StudioImportError(f"Unknown country in the Geography export: {label}")
    return code


def parse_studio_exports(texts: list[str]) -> Audience:
    """One text per `Table data.csv`; the first header cell says which export it is."""
    by_kind: dict[str, list[tuple[str, float]]] = {}
    for text in texts:
        kind, rows = _rows(text)
        if kind not in _KINDS:
            raise StudioImportError(
                f"Unknown export {kind!r}: expected one starting with "
                + ", ".join(f"'{k}'" for k in _KINDS)
            )
        by_kind[kind] = rows
    if "Viewer age" not in by_kind:
        raise StudioImportError(
            "No Viewer age export: expected columns 'Viewer age' and 'Views (%)'"
        )
    age = by_kind["Viewer age"]
    if not any(age_band(label) for label, _ in age):
        raise StudioImportError("The Viewer age export has no data rows")
    # Studio gives age and gender as separate files, so the gender is filled in afterwards.
    audience = audience_from_reports(
        [(label, "", value) for label, value in age],
        [(_country(label), round(value)) for label, value in by_kind.get("Geography", [])],
        "import",
    )
    if audience is None:
        raise StudioImportError("The Viewer age export has no data rows")
    genders = {
        label.lower().replace(" ", "_"): value for label, value in by_kind.get("Viewer gender", [])
    }
    whole = sum(genders.values())
    audience.gender_shares = None
    if whole > 0:
        audience.gender_shares = {key: value / whole for key, value in genders.items()}
    return audience
