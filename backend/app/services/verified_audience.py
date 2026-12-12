"""Turning YouTube Analytics rows (or a Studio export) into the creator's verified audience."""

import json
import re
import sqlite3

from app.models.schemas import AgeBand, Audience, VerifiedVia

BANDS: tuple[AgeBand, ...] = ("13-17", "18-24", "25-34", "35+")


def age_band(label: str) -> AgeBand | None:
    """The band for a label like `age13-17`, `13–17` or `65+`: its first integer decides."""
    match = re.search(r"\d+", label)
    if match is None:
        return None
    start = int(match.group())
    if start >= 35:
        return "35+"
    if start >= 25:
        return "25-34"
    if start >= 18:
        return "18-24"
    if start >= 13:
        return "13-17"
    return None


def _shares(totals: dict[str, float]) -> dict[str, float]:
    whole = sum(totals.values())
    if whole <= 0:
        return {}
    return {key: value / whole for key, value in totals.items()}


def audience_from_reports(
    age_gender: list[tuple[str, str, float]],
    countries: list[tuple[str, int]],
    via: VerifiedVia,
) -> Audience | None:
    """Age, gender and country shares, each normalised by its own total. None without a
    usable age row, or when the age rows sum to zero."""
    ages: dict[str, float] = {}
    genders: dict[str, float] = {}
    mapped = False
    for label, gender, value in age_gender:
        band = age_band(label)
        if band is None:
            continue
        mapped = True
        ages[band] = ages.get(band, 0.0) + value
        key = gender.strip().lower().replace(" ", "_")
        genders[key] = genders.get(key, 0.0) + value
    if not mapped or sum(ages.values()) <= 0:
        return None
    views: dict[str, float] = {}
    for code, count in countries:
        key = code.strip().upper()
        views[key] = views.get(key, 0.0) + count
    age_shares = _shares(ages)
    return Audience(
        source="verified",
        verified_via=via,
        # A band with no row (YouTube withholds small ones, 13-17 above all) stays out: absent
        # means unknown, never a verified 0%.
        age_band_shares={band: age_shares[band] for band in BANDS if band in age_shares},
        country_shares=_shares(views),
        language_mix={},
        gender_shares=_shares(genders),
    )


def save_verified_audience(conn: sqlite3.Connection, creator_id: int, audience: Audience) -> None:
    """Marks the creator verified. The caller commits."""
    conn.execute(
        "UPDATE creators SET verified_audience_json = ?, audience_age_json = ?,"
        " diaspora_json = ?, audience_source = 'verified' WHERE id = ?",
        (
            audience.model_dump_json(),
            json.dumps(audience.age_band_shares),
            json.dumps(audience.country_shares),
            creator_id,
        ),
    )
