"""How one ledger exposure weighs on a deal for the asking brand: Hard Block, Soft Warning,
Clean (with a note) or Prior partner. Pure functions; the plan's Severity rules table."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from app.models.schemas import Exposure, Finding, Severity
from app.services.creators import DEFAULT_COOLDOWN_DAYS
from app.services.orgs import fold

ORGANIC_WINDOW_DAYS = 90
SAFETY_WINDOW_DAYS = 180
SAFETY_HARD_CONFIDENCE = 0.8

# Brief exclusion tags (from `parse_brief`) → the catalog categories and Layer 3 risk categories
# that carry them. A tag
# that is not a group matches a category of its own name (`beer` → beer).
EXCLUSION_CATEGORIES: dict[str, frozenset[str]] = {
    "alcohol": frozenset({"beer", "spirits", "wine"}),
    "gambling": frozenset({"betting"}),
    "crypto": frozenset({"crypto"}),
    # Layer 3 safety risks (`RiskCategory` in detection.py) stored under their own names.
    "driving": frozenset({"dangerous_driving"}),
    "dangerous_driving": frozenset({"dangerous_driving"}),
    "explicit_language": frozenset({"explicit"}),
    "smoking": frozenset({"tobacco"}),
    "vaping": frozenset({"tobacco"}),
    "tobacco": frozenset({"tobacco"}),
}

SEVERITY_RANK: dict[Severity, int] = {
    "hard_block": 3,
    "soft_warning": 2,
    "prior_partner": 1,
    "clean": 0,
}


@dataclass(frozen=True)
class AskingBrand:
    """The brand a run is for, as severity needs it."""

    brand: str
    name_variants: tuple[str, ...]
    competitors: tuple[str, ...]
    cooldown_days: int
    exclusions: tuple[str, ...]
    # Folded competitor name -> that brand's own catalog cooldown, as the creator profile counts it.
    competitor_cooldowns: dict[str, int] = field(default_factory=lambda: {})


def excluded_categories(exclusions: Iterable[str]) -> frozenset[str]:
    """Every category the exclusion tags rule out, lower case. A group tag also rules out a
    category of its own name: a Layer 3 safety risk is stored as `alcohol`, not `beer`."""
    categories: set[str] = set()
    for tag in exclusions:
        key = tag.strip().casefold()
        categories.add(key)
        categories.update(EXCLUSION_CATEGORIES.get(key, ()))
    return frozenset(categories)


def matching_exclusion(category: str, exclusions: Iterable[str]) -> str | None:
    """The first exclusion tag (as written in the brief) that rules out `category`."""
    wanted = category.strip().casefold()
    for tag in exclusions:
        if wanted in excluded_categories([tag]):
            return tag
    return None


def age_days(posted_at: datetime, today: date) -> int:
    """Whole days since the post's local calendar day, as `active_cooldowns` counts them. A
    post dated after today counts as today."""
    day = posted_at.date() if posted_at.tzinfo is None else posted_at.astimezone().date()
    return max((today - day).days, 0)


def severity(exposure: Exposure, asking: AskingBrand, today: date) -> Finding | None:
    """The exposure's finding for the asking brand, or None when it is not relevant. A row for a
    brand outside the catalog never raises a severity."""
    if exposure.in_catalog is False:
        return None
    age = age_days(exposure.posted_at, today)
    brand = fold(exposure.brand)
    own = {fold(n) for n in (asking.brand, *asking.name_variants)}
    competitors = {fold(n) for n in asking.competitors}
    kind = exposure.exposure_type

    def found(level: Severity, reason: str) -> Finding:
        return Finding(severity=level, reason=reason, exposure=exposure)

    if kind == "paid_ad":
        if brand in own:
            return found(
                "prior_partner", f"Paid {exposure.brand} post {age} days ago: prior partner"
            )
        if brand in competitors:
            # The stricter of the asking brand's and the exposed brand's catalog cooldown, so
            # the audit is never cleaner than the creator profile's active cooldown.
            cooldown = max(
                asking.cooldown_days,
                asking.competitor_cooldowns.get(brand, DEFAULT_COOLDOWN_DAYS),
            )
            if age <= cooldown:
                return found(
                    "hard_block",
                    f"Paid {exposure.brand} post {age} days ago,"
                    f" inside the {cooldown}-day cooldown",
                )
            return found(
                "clean",
                f"Paid {exposure.brand} post {age} days ago; the {cooldown}-day cooldown has ended",
            )
        return None
    if kind in ("organic_visual", "audio_mention"):
        if brand in competitors and age <= ORGANIC_WINDOW_DAYS:
            verb = "visible in" if kind == "organic_visual" else "mentioned in"
            return found("soft_warning", f"{exposure.brand} {verb} a post {age} days ago")
        return None
    # safety_risk
    tag = matching_exclusion(exposure.category, asking.exclusions)
    if tag is None or age > SAFETY_WINDOW_DAYS:
        return None
    confidence = exposure.confidence or 0.0
    level: Severity = "hard_block" if confidence >= SAFETY_HARD_CONFIDENCE else "soft_warning"
    return found(level, f"Safety risk matching the exclusion '{tag}', {age} days ago")


def finding_order(finding: Finding) -> tuple[int, float]:
    """Sort key: worst level first, newest first within a level."""
    posted = finding.exposure.posted_at.timestamp() if finding.exposure else 0.0
    return (-SEVERITY_RANK[finding.severity], -posted)


def creator_severity(findings: Sequence[Finding]) -> Severity:
    """The worst level among the findings; `clean` when there are none."""
    if not findings:
        return "clean"
    return max(findings, key=lambda f: SEVERITY_RANK[f.severity]).severity
