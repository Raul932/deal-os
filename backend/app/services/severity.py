"""How one ledger exposure weighs on a deal for the asking brand: Hard Block, Soft Warning,
Clean (with a note) or Prior partner. Pure functions; the plan's Severity rules table."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from app.models.schemas import Exposure, Finding, Severity
from app.services.orgs import fold

ORGANIC_WINDOW_DAYS = 90
SAFETY_WINDOW_DAYS = 180
SAFETY_HARD_CONFIDENCE = 0.8

# Brief exclusion tags (from `parse_brief`) → the catalog categories that carry them. A tag
# that is not a group matches a category of its own name (`beer` → beer).
EXCLUSION_CATEGORIES: dict[str, frozenset[str]] = {
    "alcohol": frozenset({"beer", "spirits", "wine"}),
    "gambling": frozenset({"betting"}),
    "crypto": frozenset({"crypto"}),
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


def excluded_categories(exclusions: Iterable[str]) -> frozenset[str]:
    """Every category the exclusion tags rule out, lower case."""
    categories: set[str] = set()
    for tag in exclusions:
        key = tag.strip().casefold()
        categories.update(EXCLUSION_CATEGORIES.get(key, {key}))
    return frozenset(categories)


def matching_exclusion(category: str, exclusions: Iterable[str]) -> str | None:
    """The first exclusion tag (as written in the brief) that rules out `category`."""
    wanted = category.strip().casefold()
    for tag in exclusions:
        if wanted in excluded_categories([tag]):
            return tag
    return None


def _age_days(exposure: Exposure, today: date) -> int:
    """Whole days since the post's local calendar day, as `active_cooldowns` counts them. A
    post dated after today counts as today."""
    posted = exposure.posted_at
    day = posted.date() if posted.tzinfo is None else posted.astimezone().date()
    return max((today - day).days, 0)


def severity(exposure: Exposure, asking: AskingBrand, today: date) -> Finding | None:
    """The exposure's finding for the asking brand, or None when it is not relevant."""
    age = _age_days(exposure, today)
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
            cooldown = asking.cooldown_days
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
