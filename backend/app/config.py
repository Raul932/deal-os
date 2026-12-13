"""Paths and the pricing config. No secrets: those are read from the environment."""

import math
import os
import subprocess
from functools import cache
from pathlib import Path
from typing import Annotated, Literal, Self, get_args

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, model_validator

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
MOCKS_DIR = REPO_ROOT / "contracts" / "mocks"
SEED_DIR = BACKEND_ROOT / "seed"
PRICING_PATH = BACKEND_ROOT / "config" / "pricing.yaml"
CATEGORIES_PATH = BACKEND_ROOT / "config" / "categories.yaml"
INTERNAL_ASSETS_PATH = BACKEND_ROOT / "config" / "internal_assets.yaml"
CATEGORY_AUDIENCE_PATH = BACKEND_ROOT / "config" / "category_audience.yaml"
FRONTEND_URL = "http://localhost:3000"


@cache
def shared_root() -> Path:
    """The main checkout: the parent of git's common dir, so every worktree shares one `.env`
    and one `data/`. Falls back to this checkout when git is unavailable."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return REPO_ROOT
    root = Path(out).parent if out else REPO_ROOT
    # Only a real checkout counts: a bare clone or a separate git dir has no `backend/`.
    return root if (root / "backend").is_dir() else REPO_ROOT


def load_env() -> None:
    """Loads `.env` from the main checkout. Variables already set win."""
    load_dotenv(shared_root() / ".env", override=False, encoding="utf-8")


def data_dir() -> Path:
    """Runtime data directory. `DATA_DIR` is read on every call so tests can redirect it."""
    configured = os.environ.get("DATA_DIR")
    path = Path(configured) if configured else shared_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "deal_os.db"


class CpmConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default: float
    by_tier: dict[str, float]


class CastReachConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_million_median_views: float
    max: float


MAX_BRAND_FACTOR = 10.0
Factor = Annotated[float, Field(gt=0, le=MAX_BRAND_FACTOR, allow_inf_nan=False)]
# A deal term only adds to the price (#131): 1 to MAX_BRAND_FACTOR, never a discount.
SurchargeFactor = Annotated[float, Field(ge=1, le=MAX_BRAND_FACTOR, allow_inf_nan=False)]


class BrandFactorConfig(BaseModel):
    """Every creator's price factors (#117): by the brand's category (else `default`), and
    `ecosystem_partner` for a brand that is one of the organization's ecosystem partners."""

    model_config = ConfigDict(extra="forbid")

    default: Factor
    ecosystem_partner: Factor
    by_category: dict[str, Factor]


class FutureStarsWeights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    growth: float
    cadence: float
    engagement: float


class FutureStarsSeeds(BaseModel):
    """Where Future Stars discovery searches: TikTok hashtags (no `#`) and keywords, YouTube
    queries (Romania, Romanian, last `published_days` days)."""

    model_config = ConfigDict(extra="forbid")

    tiktok_hashtags: list[str]
    tiktok_queries: list[str]
    youtube_queries: list[str]


class FutureStarsDiscovery(BaseModel):
    """Result sizes and the YouTube search cap (100 quota units a search)."""

    model_config = ConfigDict(extra="forbid")

    tiktok_results_per_seed: int
    youtube_results_per_query: int
    youtube_max_searches: int
    youtube_published_days: int
    trending_results: int


class FutureStarsInfluencersClub(BaseModel):
    """The Influencers.club discovery search (#168): its filters, paging and credit floor."""

    model_config = ConfigDict(extra="forbid")

    # The values of `schemas.Platform` (schemas imports this module, so it is not imported).
    platforms: list[Literal["youtube", "tiktok", "instagram"]]
    location: str  # the location classifier's exact string
    followers_min: int
    followers_max: int
    growth_min_pct: int  # an int: the cache key of `10` and `10.0` differ
    growth_months: int
    page_size: int
    max_creators_per_platform: int
    credit_floor: float  # stop paging when the next page would go below this
    credit_per_creator: float


class FutureStarsProfileCheck(BaseModel):
    """Thresholds for the verdict on a Chrome profile check (#168)."""

    model_config = ConfigDict(extra="forbid")

    queue_size: int  # prospects a "Prepare next" writes to the queue
    followers_tolerance: float  # Doubtful when seen and stored differ by more than this share
    min_posts_30d: int
    posts_window_days: int
    min_views_ratio: float  # median views / followers


class CatalogSuggestionsConfig(BaseModel):
    """Catalog suggestions (#162): the model is asked for at most `max_model_calls_per_scan`
    campaign brands per Radar scan, and a brand whose call failed waits `retry_failed_hours`."""

    model_config = ConfigDict(extra="forbid")

    max_model_calls_per_scan: int = Field(default=5, ge=1)
    retry_failed_hours: int = Field(default=24, ge=1)


class FutureStarsConfig(BaseModel):
    """Future Stars (#96): momentum windows, model-check caps and score weights."""

    model_config = ConfigDict(extra="forbid")

    window_posts: int
    min_posts: int
    min_post_age_days: int
    max_llm_creators: int
    check_posts: int
    growth_cap: float  # growth (0.5 = +50%) at which the growth part of the score is full
    cadence_target_per_week: float
    engagement_target: float
    weights: FutureStarsWeights
    restricted_categories: list[str]  # exclusion tags, expanded by `excluded_categories`
    seeds: FutureStarsSeeds
    discovery: FutureStarsDiscovery
    influencers_club: FutureStarsInfluencersClub
    profile_check: FutureStarsProfileCheck


class SelectionConfig(BaseModel):
    """How many creators a brief run picks (#131): with no number on the brief, the good fits
    (match score at least `good_fit_min`), best first, at most `max_creators`; with no good fit,
    the top `fallback_creators`. `high_cpm_ratio`: a creator whose CPM is this many times the
    offer's or more is flagged (shown, never used to pick)."""

    model_config = ConfigDict(extra="forbid")

    max_creators: int = Field(ge=1)
    good_fit_min: float = Field(ge=0, le=1)
    fallback_creators: int = Field(ge=1)
    high_cpm_ratio: float = Field(gt=0)


Platform = Literal["youtube", "tiktok", "instagram"]


# A deliverable a creator's price can buy (#131): the formats of `deliverables.formats` in
# `config/pricing.yaml`, plus "package", the one line of an offer saved before deliverables.
DeliverableFormat = Literal[
    "youtube_integration",
    "youtube_dedicated",
    "youtube_short",
    "tiktok_video",
    "instagram_reel",
    "instagram_story_set",
    "package",
]


class FormatConfig(BaseModel):
    """One deliverable format (#131): its platform and its share of the creator's price."""

    model_config = ConfigDict(extra="forbid")

    platform: Platform
    share: Factor


class DeliverablesConfig(BaseModel):
    """Deliverable formats (#131). The creator's price buys 1 post in `main[platform]`, the main
    format of their main platform; any other format costs its `share` of that price."""

    model_config = ConfigDict(extra="forbid")

    formats: dict[str, FormatConfig]
    main: dict[str, str]
    max_quantity: int = Field(ge=1)

    @model_validator(mode="after")
    def _formats_are_known(self) -> Self:
        """Every format key must be a `DeliverableFormat`: a new format also needs its label
        and generated type, so a typo or a config-only addition fails here, at load, not in a
        brief run."""
        unknown = sorted(set(self.formats) - set(get_args(DeliverableFormat)))
        if unknown or "package" in self.formats:
            raise ValueError(
                f"deliverables.formats has unknown formats: {', '.join(unknown) or 'package'}"
            )
        return self

    @model_validator(mode="after")
    def _main_formats_exist(self) -> Self:
        for platform, fmt in self.main.items():
            known = self.formats.get(fmt)
            if known is None or known.platform != platform:
                raise ValueError(f"deliverables.main.{platform} must be a {platform} format")
        return self


Exclusivity = Literal["none", "3_months", "6_months"]


class DealTermsConfig(BaseModel):
    """Deal-term surcharges (#131): the factor of each exclusivity length, of usage rights (the
    brand may run the content as paid ads) and of peak season (Q4). The factors of the terms
    set on a deal multiply every creator's price."""

    model_config = ConfigDict(extra="forbid")

    exclusivity: dict[str, SurchargeFactor]
    usage_rights: SurchargeFactor
    peak_season: SurchargeFactor

    @model_validator(mode="after")
    def _exclusivity_lengths(self) -> Self:
        """Exactly `3_months` and `6_months`: a renamed, misspelled or missing length fails
        here, at load, not as an error on every deal that has it."""
        lengths = {length for length in get_args(Exclusivity) if length != "none"}
        if set(self.exclusivity) != lengths:
            raise ValueError(
                f"deal_terms.exclusivity must have exactly {', '.join(sorted(lengths))}; "
                f"got {', '.join(sorted(self.exclusivity)) or 'none'}"
            )
        return self


# Market Radar score (#158): the six parts of an opportunity's score, in display order
ScorePartKey = Literal["recency", "paid_posts", "creators", "views", "budget_tier", "contact"]
SCORE_PART_KEYS: tuple[ScorePartKey, ...] = (
    "recency",
    "paid_posts",
    "creators",
    "views",
    "budget_tier",
    "contact",
)


class OpportunityScoreConfig(BaseModel):
    """Radar score (#158): score = sum of weight x part, each part 0..1; weights sum to 1."""

    model_config = ConfigDict(extra="forbid")

    weights: dict[ScorePartKey, float]
    paid_posts_cap: int = Field(gt=0)  # paid posts at which the part reaches 1
    creators_cap: int = Field(gt=0)  # distinct creators at which the part reaches 1
    views_reference: int = Field(gt=0)  # campaign views at which the part reaches 1 (log scale)

    @model_validator(mode="after")
    def _weights_are_complete(self) -> Self:
        if set(self.weights) != set(SCORE_PART_KEYS):
            raise ValueError(
                f"opportunity_score.weights needs exactly: {', '.join(SCORE_PART_KEYS)}"
            )
        if any(w < 0 for w in self.weights.values()):
            raise ValueError("opportunity_score.weights must not be negative")
        if self.weights["paid_posts"] <= 0:
            raise ValueError("opportunity_score.weights.paid_posts must be above 0")
        if abs(sum(self.weights.values()) - 1) > 1e-6:
            raise ValueError("opportunity_score.weights must sum to 1")
        return self


class PricingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    creator_cpm_eur: CpmConfig
    slot_base_eur: dict[str, float]
    integration_multiplier: dict[str, float]
    cast_reach_factor: CastReachConfig
    tier2_budget_multiplier: float
    campaign_gap_days: int
    campaign_min_creators: int
    creator_tier_min_views: dict[str, int]
    campaign_window_days: int
    opportunity_active_days: int
    opportunity_decay_days: int
    budget_tier_weight: dict[str, float]
    counter_budget_steps: list[float]
    instagram_reach_rate: dict[str, float]
    watchlist_auto_promote: int
    watchlist_trending_results: int
    watchlist_non_creator_names: list[str]
    watchlist_non_creator_words: list[str]
    brand_factor: BrandFactorConfig
    future_stars: FutureStarsConfig
    opportunity_score: OpportunityScoreConfig
    radar_spend_floor_eur: dict[str, float]
    selection: SelectionConfig
    deliverables: DeliverablesConfig
    deal_terms: DealTermsConfig
    catalog_suggestions: CatalogSuggestionsConfig = CatalogSuggestionsConfig()

    @model_validator(mode="after")
    def _spend_floor_covers_every_tier(self) -> Self:
        """Every budget tier needs a finite floor above 0 (#158): fail at load, not in a scan."""
        floors = self.radar_spend_floor_eur
        tiers = ("low", "mid", "high")  # schemas.BudgetTier (schemas imports this module)
        if set(floors) != set(tiers):
            raise ValueError(
                f"radar_spend_floor_eur needs exactly the tiers {', '.join(tiers)}, "
                f"got {', '.join(sorted(floors)) or 'none'}"
            )
        bad = sorted(t for t, v in floors.items() if not math.isfinite(v) or v <= 0)
        if bad:
            raise ValueError(f"radar_spend_floor_eur must be above 0 and finite: {', '.join(bad)}")
        return self

    @model_validator(mode="after")
    def _factor_categories_exist(self) -> Self:
        known = load_categories()
        unknown = sorted(set(self.brand_factor.by_category) - set(known))
        if unknown:
            raise ValueError(
                f"brand_factor.by_category has categories that are not in categories.yaml: "
                f"{', '.join(unknown)}"
            )
        return self


def load_pricing(path: Path | None = None) -> PricingConfig:
    source = path or PRICING_PATH
    return PricingConfig.model_validate(yaml.safe_load(source.read_text(encoding="utf-8")))


@cache
def load_categories() -> tuple[str, ...]:
    """The shared sponsor categories, in file order."""
    raw: object = yaml.safe_load(CATEGORIES_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not all(isinstance(c, str) for c in raw):  # pyright: ignore[reportUnknownVariableType]
        raise ValueError(f"{CATEGORIES_PATH.name} must be a list of names")
    return tuple(str(c) for c in raw)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


# The age bands of `schemas.AgeBand` (schemas imports this module, so they are repeated here).
TargetAgeBand = Literal["13-17", "18-24", "25-34", "35+"]
CountryCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class CategoryTarget(BaseModel):
    """A category's default target audience (#159): the age bands and the countries a
    counter-campaign aims at when the campaign creators have no audience data."""

    model_config = ConfigDict(extra="forbid")

    age_bands: list[TargetAgeBand] = Field(min_length=1)
    countries: list[CountryCode] = Field(min_length=1)


class CategoryAudienceConfig(BaseModel):
    """Every category of categories.yaml with its default target, no other category, and the
    target for a brand with no known category."""

    model_config = ConfigDict(extra="forbid")

    default: CategoryTarget
    by_category: dict[str, CategoryTarget]

    def target(self, category: str | None) -> tuple[CategoryTarget, str]:
        """The category's default target and its name for a step detail ("beauty"), else the
        general default ("general")."""
        found = self.by_category.get(category or "")
        return (found, category or "") if found else (self.default, "general")

    @model_validator(mode="after")
    def _every_category_once(self) -> Self:
        known = set(load_categories())
        unknown = sorted(set(self.by_category) - known)
        missing = sorted(known - set(self.by_category))
        if unknown or missing:
            raise ValueError(
                "category_audience.yaml must name every category of categories.yaml and no"
                f" other: unknown {unknown or 'none'}, missing {missing or 'none'}"
            )
        return self


def load_category_audience(path: Path | None = None) -> CategoryAudienceConfig:
    """The default target audience of each sponsor category, and the general default."""
    source = path or CATEGORY_AUDIENCE_PATH
    return CategoryAudienceConfig.model_validate(yaml.safe_load(source.read_text(encoding="utf-8")))
