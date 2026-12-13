"""The API contract: every request and response shape, plus the LLM-only schemas.

Shared file (see CLAUDE.md, Lanes). Money is float euros; timestamps are `datetime`;
day-level dates are `date`. Optional fields default to `None`; list fields on request models
default to empty.
"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.config import (
    MAX_BRAND_FACTOR,
    DeliverableFormat,
    Exclusivity,
    Platform,
    ScorePartKey,
    load_pricing,
)

IndexStatus = Literal["pending", "indexing", "ready", "failed"]
ExposureType = Literal["paid_ad", "organic_visual", "audio_mention", "safety_risk"]
Severity = Literal["hard_block", "soft_warning", "clean", "prior_partner"]
IntegrationLevel = Literal["subtle", "prop", "hero"]
ProductionType = Literal["film", "youtube_show", "music_video"]
SlotStatus = Literal["draft", "approved", "rejected", "published", "reserved", "sold"]
InternalKind = Literal["music_sync", "owned_event", "cameo"]
EntityKind = Literal["label", "agency", "production_company", "event"]
BudgetTier = Literal["low", "mid", "high"]
AudienceSource = Literal["verified", "estimated"]
VerifiedVia = Literal["oauth", "import"]
OfferSource = Literal["brief", "radar", "production"]
RunStatus = Literal["running", "done", "error"]
PreviewVariant = Literal["subtle", "hero"]
ImageKind = Literal["buyer", "suggested", "still"]
DetectionKind = Literal["logo", "product", "text", "risk"]
Shares = dict[str, float]  # label → share between 0 and 1
FitScore = Annotated[int, Field(ge=1, le=10)]
PricingMode = Literal["cpm", "premium"]
FactorSource = Literal["creator", "org", "default"]
AgeBand = Literal["13-17", "18-24", "25-34", "35+"]
# A creator's size by median views (`pricing.creator_tier`, bounds in pricing.yaml).
PriceTier = Literal["micro", "mid", "top"]
WatchStatus = Literal["candidate", "watching", "dismissed"]
WatchSource = Literal["youtube_trending", "paid_post", "manual"]
# The stage of the brand's funnel a brief aims at, and the one an offer line serves (#131).
FunnelStage = Literal["awareness", "consideration", "conversion"]


# --- Organizations and setup -------------------------------------------------------------


class Organization(BaseModel):
    id: int
    name: str
    slug: str
    created_at: datetime


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1)


class SetupStatus(BaseModel):
    organization: Organization
    entities_count: int
    creators_count: int
    sponsors_count: int
    creators_indexing: int


class Entity(BaseModel):
    id: int
    name: str
    kind: EntityKind


class EntityCreate(BaseModel):
    name: str
    kind: EntityKind


class Sponsor(BaseModel):
    id: int
    brand: str
    category: str
    competitors: list[str]
    adjacent_categories: list[str]
    cooldown_days: int
    budget_tier: BudgetTier
    age_restriction: str | None = None
    is_ecosystem_partner: bool
    name_variants: list[str]
    notes: str | None = None
    # #182: a roster sponsor was added by hand or has a `paid_ad` by a roster creator.
    # None = not computed: only GET /api/sponsors and the sponsor write paths fill them.
    is_roster_sponsor: bool | None = None
    roster_paid_posts: int | None = None


class SponsorCreate(BaseModel):
    brand: str
    category: str
    competitors: list[str] = []
    adjacent_categories: list[str] = []
    cooldown_days: int = 60
    budget_tier: BudgetTier = "mid"
    age_restriction: str | None = None
    is_ecosystem_partner: bool = False
    name_variants: list[str] = []
    notes: str | None = None


class SponsorUpdate(BaseModel):
    """Every field optional: `None` leaves the stored value unchanged."""

    brand: str | None = None
    category: str | None = None
    competitors: list[str] | None = None
    adjacent_categories: list[str] | None = None
    cooldown_days: int | None = None
    budget_tier: BudgetTier | None = None
    age_restriction: str | None = None
    is_ecosystem_partner: bool | None = None
    name_variants: list[str] | None = None
    notes: str | None = None


class SponsorSuggestRequest(BaseModel):
    brand: str


class CompetitorExpansion(BaseModel):
    """LLM schema: the competitor set for a brand."""

    category: str
    competitors: list[str]
    adjacent_categories: list[str]
    cooldown_days: int
    name_variants: list[str]


SuggestionSource = Literal["chrome", "model"]


class CatalogSuggestion(BaseModel):
    """A sponsor catalog entry a rep can approve (#162): from the Chrome research file
    (`competitors_suggested.json`) or from the model, for a Radar campaign brand that is not in
    the catalog. `category` is `None` when the research gave none on the shared list: the rep
    picks one on approval. `campaign_brand` is the current Radar campaign brand (often an
    account handle) the suggestion names."""

    id: int
    brand: str
    category: str | None
    competitors: list[str]
    name_variants: list[str]
    reason: str | None
    source: SuggestionSource
    suggested_at: date | None
    campaign_brand: str | None


class SuggestionApproval(BaseModel):
    """The rep's edits on approval: `None` keeps the suggestion's value."""

    brand: str | None = None
    category: str | None = None


# An organization's default multiplier: 0.01 to the shared maximum (Setup's editor says so).
RuleFactor = Annotated[float, Field(ge=0.01, le=MAX_BRAND_FACTOR, allow_inf_nan=False)]


class PricingRules(BaseModel):
    """The organization's default price multipliers (#117): per category, for all other
    categories, and for a brand that is one of its ecosystem partners. An organization that
    never saved its own uses the values of `pricing.yaml`."""

    model_config = ConfigDict(extra="forbid")

    other_factor: RuleFactor  # all other categories, and a brief with no category
    partner_factor: RuleFactor  # ecosystem-partner discount
    category_factors: dict[str, RuleFactor]  # the categories with their own default


class PricingRulesView(PricingRules):
    categories: list[str]  # every shared category, for "Add a category"


class ImportCounts(BaseModel):
    created: int
    updated: int
    skipped: int
    errors: list[str]


# --- Creators and the ledger -------------------------------------------------------------


class Handles(BaseModel):
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None
    tiktok_handle: str | None = None
    instagram_handle: str | None = None


class CreatorSummary(BaseModel):
    id: int
    name: str
    entity_id: int | None = None
    entity_name: str | None = None
    is_roster: bool
    handles: Handles
    avatar_url: str | None = None
    median_views_10: int | None = None
    comments_to_views: float | None = None
    default_cpm_eur: float | None = None
    audience_source: AudienceSource | None = None
    # the audience to show: the verified one when there is one, else the estimate
    audience: "Audience | None" = None
    index_status: IndexStatus
    index_error: str | None = None
    paid_exposures_count: int
    active_cooldowns_count: int
    is_premium: bool = False
    base_fee_eur: float | None = None
    refused_categories: list[str] = []
    category_factors: dict[str, float] = {}  # the creator's own multiplier per category
    # what they make, for whom, in what tone: one model call over their posts (#131)
    content_profile: str | None = None
    # what the creators page filters read (#131): platforms with a handle (youtube, tiktok,
    # instagram order), the size by median views (None without views), and the largest band
    # of `audience` (ties go to the younger band; None without an audience)
    platforms: list[Platform] = []
    price_tier: PriceTier | None = None
    top_age_band: AgeBand | None = None


# A creator's own category multiplier: 0.01 to the shared maximum (the editor says so).
OwnFactor = Annotated[float, Field(ge=0.01, le=MAX_BRAND_FACTOR, allow_inf_nan=False)]


class CreatorUpdate(BaseModel):
    """A creator's details and pricing rules. A field that is not sent keeps the stored
    value. `entity_id` and `default_cpm_eur` sent as null are cleared (read
    `model_fields_set`); null on any other field keeps it. An unknown field is a 422."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    entity_id: int | None = None
    is_roster: bool | None = None
    is_premium: bool | None = None
    base_fee_eur: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    default_cpm_eur: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    refused_categories: list[str] | None = None
    category_factors: dict[str, OwnFactor] | None = None


class CreatorCreate(BaseModel):
    name: str
    is_roster: bool = True
    entity_id: int | None = None
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None
    tiktok_handle: str | None = None
    instagram_handle: str | None = None
    notes: str | None = None


class Exposure(BaseModel):
    id: int
    creator_id: int
    creator_name: str
    content_item_id: int | None = None
    brand: str
    category: str
    exposure_type: ExposureType
    platform: Platform
    post_url: str
    external_id: str | None = None
    posted_at: datetime
    timestamp_sec: int | None = None
    evidence_url: str
    evidence_frame_url: str | None = None
    matched_text: str | None = None
    confidence: float | None = None
    # False: a brand named by a disclosed post that matches no catalog brand: never a severity.
    # Optional so older clients and mocks need no value (None counts as in the catalog).
    in_catalog: bool | None = None
    # True: an Instagram or TikTok story; the evidence frame is the saved screenshot (#114).
    # Optional like in_catalog, so older clients and fixtures need no value (None = not a story).
    is_story: bool | None = None
    # When the Chrome session saved the story's screenshot; None for posts and older rows (#164).
    captured_at: datetime | None = None


class AudienceEstimate(BaseModel):
    """LLM schema: an audience estimated from comments and content."""

    age_band_shares: Shares
    confidence: float
    country_shares: Shares
    language_mix: Shares
    sentiment: float


class Audience(BaseModel):
    source: AudienceSource
    age_band_shares: Shares
    country_shares: Shares
    language_mix: Shares
    gender_shares: Shares | None = None
    sentiment: float | None = None
    confidence: float | None = None
    verified_via: VerifiedVia | None = None


class Cooldown(BaseModel):
    creator_id: int
    creator_name: str
    brand: str
    category: str
    started_at: date
    ends_at: date
    days_left: int
    exposure_id: int | None = None


class CreatorMetrics(BaseModel):
    median_views_10: int | None = None
    comments_to_views: float | None = None
    posts_per_week: float | None = None
    content_items_count: int


class WatchReason(BaseModel):
    """Why an outside creator is watched: a source, a sentence and the post that proves it."""

    source: WatchSource
    text: str
    evidence_url: str
    seen_on: date


class CategoryPrice(BaseModel):
    """One row of the pricing editor: a category and the creator's price for a brand in it,
    with no partner discount."""

    category: str
    default_factor: float  # the organization's multiplier for this category
    own_factor: float | None = None
    refused: bool = False
    price_eur: float | None = None  # None when refused or when there is no base


class CreatorPricing(BaseModel):
    """A creator's pricing rules and the prices they give, as the pricing editor shows them.
    Every figure comes from `pricing.py`."""

    mode: PricingMode
    base_eur: float | None  # None: views × CPM and no median views yet
    cpm_eur: float | None  # cpm mode: the CPM in use (own, else the tier's)
    tier_cpm_eur: float | None  # the tier's CPM, for the placeholder; None without views
    other_factor: float  # the organization's default for all other categories
    partner_factor: float
    listed: list[CategoryPrice]  # org defaults ∪ own ∪ refused ∪ extra, categories.yaml order
    categories: list[str]  # every shared category


class CreatorPricingDraft(BaseModel):
    """Unsaved pricing rules, for the editor's preview. Nothing is saved."""

    model_config = ConfigDict(extra="forbid")

    is_premium: bool
    base_fee_eur: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    default_cpm_eur: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    refused_categories: list[str] = []
    category_factors: dict[str, OwnFactor] = {}
    extra_categories: list[str] = []  # rows the editor added that have no rule yet


class CreatorProfile(BaseModel):
    creator: CreatorSummary
    metrics: CreatorMetrics
    estimated_audience: Audience | None = None
    verified_audience: Audience | None = None
    tone_summary: str | None = None
    exposures: list[Exposure]
    cooldowns: list[Cooldown]
    watch_reasons: list[WatchReason] = []
    pricing: CreatorPricing


# --- Watchlist ---------------------------------------------------------------------------


class WatchCandidate(BaseModel):
    id: int
    name: str
    platform: Platform  # where the person was first found
    handles: Handles
    avatar_url: str | None = None
    status: WatchStatus
    creator_id: int | None = None
    first_seen: date
    last_seen: date
    reasons: list[WatchReason]  # newest evidence first


class WatchDiscovery(BaseModel):
    new_candidates: int
    promoted_ids: list[int]  # candidate ids promoted by this run
    notes: list[str]
    candidates: list[WatchCandidate]  # strongest first


# --- Inbound -----------------------------------------------------------------------------


class ParsedBrief(BaseModel):
    """LLM schema: a brand brief parsed from text or a PDF."""

    brand: str | None = None
    category: str | None = None
    budget_eur: float | None = None  # only when the brief states euros; never converted
    target_age_bands: list[AgeBand]
    target_countries: list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$")]]
    objectives: list[str]
    mandatory_messages: list[str]
    exclusions: list[str]
    timeline: str | None = None
    # the largest audience share under 18 the brief allows, 0-1; only when the brief states it
    max_under18_share: Annotated[float, Field(ge=0, le=1)] | None = None
    # how many creators the brief asks for (#131); None: the run picks the good fits
    creators_wanted: Annotated[int, Field(ge=1, le=50)] | None = None
    # the funnel stage the objectives aim at (#131); None when they do not say. Shown only:
    # it changes no score, price or order, and is not part of `offers.brief_key`.
    objective_stage: FunnelStage | None = None
    # Set by a Radar build when the target is the category's planning default, not measured
    # audience (#159): the default's name, e.g. "beauty". Shown, never asked of the model.
    target_default: str | None = None


class BriefRunRequest(BaseModel):
    brief: ParsedBrief
    competitors: list[str] | None = None  # None = use the catalog


class RunEvent(BaseModel):
    step: str
    status: RunStatus
    detail: str
    result_id: int | None = None


class ScoreParts(BaseModel):
    audience_fit: float | None = None
    engagement_momentum: float | None = None
    category_affinity: float | None = None
    tone_fit: float | None = None
    brand_fit: float | None = None  # the model's 1-10 brand fit / 10; None when unavailable


class Finding(BaseModel):
    severity: Severity
    reason: str
    exposure: Exposure | None = None


class InVoiceConcept(BaseModel):
    """LLM schema: an integration idea written in the creator's own voice."""

    title: str
    hook: str
    format: str
    beats: list[str]
    quoted_snippet_id: str


class PriceBuild(BaseModel):
    """How a creator's offer price was built: base × category multiplier × partner factor.
    `mode` "premium" is a fixed base fee; "cpm" is views / 1000 × `base_cpm_eur`.
    `factor_source` says where the category multiplier comes from: the creator's own rule,
    the organization's default for the category, or the default for all other categories."""

    mode: PricingMode
    base_eur: float
    base_cpm_eur: float | None = None
    category: str | None
    category_factor: float
    factor_source: FactorSource
    partner_factor: float


# Why a Tier 1 creator was not included at the run (#131): over the budget, below the good-fit
# line, or the list was already full.
BenchReason = Literal["over_budget", "weak_fit", "not_needed"]


class FormatOption(BaseModel):
    """A format the creator can deliver and its share of the creator's price (1.0 for the main
    format of their main platform)."""

    # Required in the generated type: the frontend takes its bound from here.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    format: DeliverableFormat
    share: float
    # The most of this format one package may hold: `deliverables.max_quantity` in pricing.yaml.
    max_quantity: int = Field(default_factory=lambda: load_pricing().deliverables.max_quantity)


class Deliverable(BaseModel):
    """One line of a creator's package: quantity × unit, the unit the creator's price × share."""

    format: DeliverableFormat
    quantity: int
    share: float
    unit_eur: float
    total_eur: float


class OfferCreator(BaseModel):
    creator_id: int
    name: str
    avatar_url: str | None = None
    entity_name: str | None = None
    match_score: float
    score_parts: ScoreParts
    severity: Severity
    findings: list[Finding]
    audience: Audience | None = None
    median_views_10: int
    cpm_eur: float
    price_eur: float
    included: bool
    concepts: list[InVoiceConcept]
    pricing_mode: PricingMode = "cpm"
    price_build: PriceBuild | None = None  # None on an offer saved before #117
    # The model's judgement of the creator against the brief (#131): 1-10 and one sentence.
    # None on an offer saved before it, or when the model was unavailable.
    brand_fit: FitScore | None = None
    brand_fit_reason: str | None = None
    # Set on a creator the run benched; None on an included one and on an offer saved before.
    bench_reason: BenchReason | None = None
    # Deliverables (#131), set on Tier 1 creators. Empty on an offer saved before them: such a
    # creator shows "1 × Standard package" and offers no formats.
    main_platform: Platform | None = None
    formats: list[FormatOption] = []
    deliverables: list[Deliverable] = []
    # Why this creator (#159): up to 2 reasons from the score parts, on Tier 1 creators only;
    # empty on excluded creators and on offers saved before #159
    why: list[str] = Field(default_factory=list)


class InternalAsset(BaseModel):
    id: str
    kind: InternalKind
    name: str
    description: str
    price_eur: float
    # The funnel role (#131), set only in the client view (`SharedOffer.internal_assets`); on
    # an offer the roles are in `Offer.roles`.
    role: FunnelStage | None = None


class OfferTier(BaseModel):
    creators: list[OfferCreator]
    slots: "list[Slot]"
    internal_assets: list[InternalAsset]
    total_eur: float


OfferStatus = Literal["draft", "sent", "won", "lost"]
# A Tier 2 slot of a deal, now: free, held or sold by this deal or another one, not held by a
# deal that once held it or is archived, or no longer
# in the Vault (#142).
OfferSlotState = Literal[
    "available",
    "held_here",
    "held_elsewhere",
    "sold_here",
    "sold_elsewhere",
    "not_held",
    "gone",
]
OfferEventKind = Literal["built", "edited", "status", "archived", "restored", "terms", "client"]

# The client's answer on the link (#131): accept the offer, or ask for changes. An accept takes
# the creators only (Tier 1) or the creators and the Tier 2 extras.
AnswerKind = Literal["accepted", "changes"]
AcceptTier = Literal["tier1", "tier2"]


class ClientAnswerRequest(BaseModel):
    """`POST /api/share/{token}/answer`: the client's name, an optional note and, for an accept,
    what is accepted (`tier1` when not sent)."""

    model_config = ConfigDict(extra="forbid")

    kind: AnswerKind
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    tier: AcceptTier | None = None
    # The total the client saw when it accepted, in cents: an accept is priced at that figure or
    # refused (409) when the offer changed since (#131). Required for an accept.
    shown_total_cents: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def _accept_needs_the_shown_total(self) -> "ClientAnswerRequest":
        if self.kind == "accepted" and self.shown_total_cents is None:
            raise ValueError("an accept needs shown_total_cents")
        return self


class ClientAnswer(BaseModel):
    """The answer stored on the deal. `tier` and `total_eur` (the Tier 1 or Tier 2 total when it
    was accepted) are None for "changes"."""

    kind: AnswerKind
    name: str
    note: str | None
    tier: AcceptTier | None
    total_eur: float | None
    at: datetime
    # The Vault slots a "Creators only" accept left out: they stay off the deal after an archive
    # and a restore.
    declined_slot_ids: list[int] = []


# Deal terms (#131): each one set multiplies every creator's price by its factor in
# `deal_terms` of `config/pricing.yaml`. Slots, owned events and tracks are not surcharged.


class DealTerms(BaseModel):
    """The terms set on a deal: exclusivity by length, usage rights (the brand may run the
    content as paid ads) and peak season (the campaign runs in Q4)."""

    model_config = ConfigDict(extra="forbid")

    exclusivity: Exclusivity = "none"
    usage_rights: bool = False
    peak_season: bool = False


class TermLine(BaseModel):
    """One set term as the build-up shows it: "Exclusivity, 3 months" × 1.3."""

    label: str
    factor: float


class TermOptions(BaseModel):
    """The configured factor of every term, for the deal page's terms panel."""

    exclusivity: dict[str, float]
    usage_rights: float
    peak_season: float


class OfferReach(BaseModel):
    """The offer's reach (#131), from the included creators with the saved edits and terms: the
    projected views (the sum of their median views over the last 10 posts) and the offer's CPM
    (their total over those views; None without views). `high_cpm_ratio` is the configured
    multiple of the offer CPM at which a card says "High price for the reach". Creators only:
    Tier 2 slots and owned events change neither figure. Shown only, never used to pick."""

    projected_views: int
    cpm_eur: float | None
    high_cpm_ratio: float


class LineRoles(BaseModel):
    """The funnel role of every offer line (#131), from `config/funnel.yaml`: creators by id
    (their main platform), slots by id (their integration level), owned events and tracks by
    their `InternalAsset.id` (their kind). A line with no role is left out. Shown only."""

    creators: dict[int, FunnelStage] = {}
    slots: dict[int, FunnelStage] = {}
    assets: dict[str, FunnelStage] = {}


class CreatorTracking(BaseModel):
    """An included creator's promo code and tracked link (#131), from `services/tracking.py`:
    the same brand, deal and creator always give the same code and link. `link` is None until
    the deal has a landing page."""

    creator_id: int
    name: str
    code: str
    link: str | None


class CreatorEdit(BaseModel):
    """A saved override on one editable Tier 1 creator. The run's tiers are never rewritten."""

    model_config = ConfigDict(extra="forbid")

    included: bool
    cpm_eur: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)] | None = (
        None  # CPM creators only
    )
    fee_eur: Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)] | None = (
        None  # base-fee creators only
    )
    # The creator's package (#131): quantity by format, each 0-10; None keeps the run's package.
    deliverables: dict[DeliverableFormat, Annotated[int, Field(ge=0)]] | None = None


class OfferEvent(BaseModel):
    at: datetime
    kind: OfferEventKind
    detail: str


class OfferRun(BaseModel):
    id: int
    created_at: datetime
    total_eur: float
    status: OfferStatus


class OfferSummary(BaseModel):
    id: int
    source: OfferSource
    brand: str
    category: str
    status: OfferStatus
    created_at: datetime
    updated_at: datetime | None
    archived_at: datetime | None
    total_eur: float  # Tier 1 with saved edits
    budget_eur: float | None
    included_count: int
    blocked_count: int
    earlier_runs: list[OfferRun]
    # The offer's reach (#131), like `Offer.reach`: 0 and None with no included creator.
    projected_views: int = 0
    cpm_eur: float | None = None


class OfferPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: OfferStatus | None = None
    edits: dict[int, CreatorEdit] | None = None  # replaces the saved edits
    archived: bool | None = None
    terms: DealTerms | None = None  # replaces the saved terms (#131)
    # The deal's landing page (#131): "" clears it; anything but an http(s) URL is refused.
    # Allowed on a Won deal: the Results section sets it after the accept.
    landing_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = (
        None
    )


class Offer(BaseModel):
    id: int
    source: OfferSource
    brand: str
    category: str
    created_at: datetime
    parsed_brief: ParsedBrief
    competitors: list[str]
    cooldown_days: int
    tier1: OfferTier
    tier2: OfferTier
    excluded: list[OfferCreator]
    share_token: str
    source_campaign_id: int | None = None
    status: OfferStatus = "draft"
    edits: dict[int, CreatorEdit] = {}
    updated_at: datetime | None = None
    archived_at: datetime | None = None
    events: list[OfferEvent] = []
    # Tier 1 with the saved edits, from `offers.current_total`; set when the offer is read.
    current_total: float | None = None
    # Where each Tier 2 slot stands now, by slot id, from `holds.offer_slot_states`; set when
    # the offer is read (#142).
    slot_states: dict[int, OfferSlotState] = {}
    # What the run says about its pick (#131): no strong fit, or fewer than the brief wanted.
    selection_note: str | None = None
    # The deal's terms (#131); none set on an offer saved before them. `term_lines` (the set
    # ones with their factors) and `term_options` (every configured factor) are set when the
    # offer is read.
    terms: DealTerms = DealTerms()
    # The factors of the set terms as saved with the deal ("exclusivity", "usage_rights",
    # "peak_season"): pricing reads these, never the config, so a changed config leaves a saved
    # deal at its price. Empty for an offer saved before they were kept: the config's then.
    term_factors: dict[str, float] = Field(default_factory=dict, exclude=True)
    term_lines: list[TermLine] = []
    term_options: TermOptions | None = None
    # Projected views and the offer CPM (#131), from `offers.reach_of`; set when the offer is read.
    reach: OfferReach | None = None
    # The client's answer on the link (#131); None until it answers. An accept is cleared when
    # the status leaves Won, a "changes" answer when the rep saves new edits or terms.
    answer: ClientAnswer | None = None
    # The funnel role of every line (#131), from `offers.line_roles`; set when the offer is read.
    roles: LineRoles = LineRoles()
    # Campaign results (#131): the landing page the rep typed, each included creator's code and
    # tracked link (set when the offer is read), and the stored proof reports, one per creator.
    landing_url: str | None = None
    tracking: list[CreatorTracking] = []
    proofs: "list[ProofReport]" = []


class SharedAudience(BaseModel):
    """A creator audience as the client sees it: no sentiment, confidence or verified_via."""

    source: AudienceSource
    age_band_shares: Shares
    country_shares: Shares
    language_mix: Shares
    gender_shares: Shares | None = None


class SharedConcept(BaseModel):
    """An integration idea as the client sees it: no quoted_snippet_id."""

    title: str
    hook: str
    format: str
    beats: list[str]


class SharedDeliverable(BaseModel):
    """One line of a creator's package as the client sees it: the format and how many (#131)."""

    format: DeliverableFormat
    quantity: int


class SharedCreator(BaseModel):
    """A creator as the client sees it: no id, score, findings or price build."""

    name: str
    entity_name: str | None
    avatar_url: str | None
    median_views_10: int
    audience: SharedAudience | None
    concepts: list[SharedConcept]
    price_eur: float
    # What the price buys, after the saved edits (#131); "1 × package" on an old offer.
    deliverables: list[SharedDeliverable] = []
    # The funnel role of the creator's main platform (#131); None when it has none.
    role: FunnelStage | None = None
    # The creator's promo code and tracked link (#131); the link is None without a landing page.
    code: str | None = None
    link: str | None = None


class SharedSlot(BaseModel):
    """A Tier 2 Vault slot as the client sees it, with the offer brand's preview."""

    production_title: str
    production_type: ProductionType
    scene_number: int
    scene_heading: str
    integration_level: IntegrationLevel | None
    value_eur: float
    preview_url: str | None
    # The funnel role of the integration level (#131); None without a level.
    role: FunnelStage | None = None


class SharedOffer(BaseModel):
    """The client view of an offer (`GET /api/share/{token}`): the creators included after the
    saved edits, at their saved prices. No blocked or excluded creator, findings or scores."""

    organization: str
    brand: str
    category: str
    created_at: datetime
    target_age_bands: list[AgeBand]
    target_countries: list[str]
    timeline: str | None
    objectives: list[str]
    # Set when the target is a category's planning default, not the brand's audience (#159): the
    # client link never presents it as the brand's real audience.
    target_default: str | None = None
    competitors: list[str]
    cooldown_days: int
    creators: list[SharedCreator]
    tier1_total_eur: float
    slots: list[SharedSlot]
    internal_assets: list[InternalAsset]
    tier2_total_eur: float
    # The deal terms included in the creators' prices (#131), one line per set term.
    term_lines: list[TermLine] = []
    # The offer's reach (#131): projected views of the creators above and their total over
    # those views. A projection from each creator's median views; creators only.
    projected_views: int = 0
    cpm_eur: float | None = None
    # The client's answer (#131). `can_answer`: the deal is Draft or Sent, not archived, not
    # answered and has an included creator. `has_tier2`: the offer has Tier 2 extras, so an
    # accept chooses "Creators only" or "Creators and Tier 2 extras".
    answer: ClientAnswer | None = None
    can_answer: bool = False
    has_tier2: bool = False
    # The brief's funnel stage (#131), so the sheet marks the lines that serve it.
    objective_stage: FunnelStage | None = None


# --- Contract draft (#131) ------------------------------------------------------------------


class ContractCreator(BaseModel):
    """One included creator in the contract draft: what they deliver and one price (terms in)."""

    name: str
    deliverables: list[SharedDeliverable]
    price_eur: float


class ContractExtra(BaseModel):
    """A Tier 2 slot or owned event, listed only when the client accepted the Tier 2 extras."""

    label: str
    detail: str | None
    price_eur: float


class ContractDraft(BaseModel):
    """`GET /api/offers/{id}/contract`: a printable draft built from the saved offer. `total_eur`
    is the deal page's total (the Tier 2 total when the client accepted the extras).
    `exclusivity_line` is the exclusivity set on the deal, else the brief's cooldown, else None."""

    offer_id: int
    organization: str
    brand: str
    saved_at: datetime
    creators: list[ContractCreator]
    extras: list[ContractExtra]
    total_eur: float
    timeline: str | None
    mandatory_messages: list[str]
    term_lines: list[TermLine]
    exclusivity_line: str | None
    answer: ClientAnswer | None


# --- Production and the Vault ------------------------------------------------------------


class CastMemberInput(BaseModel):
    creator_id: int
    character: str | None = None


class CastMember(BaseModel):
    creator_id: int
    name: str
    character: str | None = None
    median_views_10: int | None = None
    reach_uplift_percent: float = 0.0  # (cast reach factor - 1) * 100, one decimal


AnalysisStatus = Literal["analyzing", "ready", "failed"]
TypeSource = Literal["pending", "detected", "user"]


class ProductionRun(BaseModel):
    """The production's analysis run, saved in its row (#116)."""

    status: AnalysisStatus
    step_names: list[str]  # app.graphs.production.STEPS, in order
    events: list[RunEvent] = []  # one per step that has started, its latest status
    error: str | None = None  # failed: why. ready: a warning (scenes not checked)
    started_at: datetime | None = None


class Production(BaseModel):
    id: int
    title: str
    type: ProductionType
    type_source: TypeSource = "user"
    entity_id: int | None = None
    entity_name: str | None = None
    budget_eur: float | None = None  # None: not set
    cast: list[CastMember]
    dismissed_cast: list[int] = []  # creators whose "named in the script" suggestion was dismissed
    created_at: datetime
    run: ProductionRun


class ProductionSummary(BaseModel):
    """One row of the organization's scripts (#116)."""

    id: int
    title: str
    type: ProductionType
    type_source: TypeSource
    entity_name: str | None = None
    created_at: datetime
    status: AnalysisStatus
    step: str | None = None  # the running step, or the step that failed
    step_number: int | None = None  # 1-based position of `step`
    step_count: int
    error: str | None = None
    slot_count: int  # sponsor slots that are not rejected
    draft_slots: int
    slots_value_eur: float  # pricing.offer_total over the same slots
    removable: bool  # not analyzing, no published/reserved/sold slot


class ProductionUpdate(BaseModel):
    """Only the fields that are sent are applied; `null` clears `entity_id` and `budget_eur`."""

    title: str | None = None
    type: ProductionType | None = None
    entity_id: int | None = None
    budget_eur: float | None = None  # a number must be > 0
    cast: list[CastMemberInput] | None = None
    dismissed_cast: list[int] | None = None


class CharacterSlots(BaseModel):
    name: str
    slots: int


class CastSuggestion(BaseModel):
    creator_id: int
    name: str
    character: str | None = None  # set when the name is also a character of the script


class ProductionCreated(BaseModel):
    production_id: int


class Scene(BaseModel):
    """LLM schema: one scene of a script."""

    scene_number: int
    heading: str
    text: str


class SceneList(BaseModel):
    """LLM schema: a script split into scenes."""

    scenes: list[Scene]


class SceneOpportunity(BaseModel):
    """LLM schema: one placement opportunity in a scene."""

    scene_number: int
    source_lines: list[str]
    category: str
    integration_level: IntegrationLevel
    character: str | None = None
    fit_score: FitScore
    fit_reason: str
    safety_flag: bool
    safety_reason: str | None = None


class SceneRewrite(BaseModel):
    """LLM schema: the scene's lines rewritten for a subtle and a hero integration."""

    original_lines: list[str]
    subtle_lines: list[str]
    hero_lines: list[str]


class SuggestedBrand(BaseModel):
    brand: str
    reason: str
    is_affinity: bool


class BlockedBrand(BaseModel):
    brand: str
    reason: str
    exposure: Exposure | None = None


class SlotPreview(BaseModel):
    slot_id: int
    brand: str
    variant: PreviewVariant
    image_url: str


class Slot(BaseModel):
    id: int
    production_id: int
    production_title: str
    production_type: ProductionType
    scene_number: int
    scene_heading: str
    category: str
    integration_level: IntegrationLevel | None = None
    character: str | None = None
    fit_score: FitScore | None = None
    fit_reason: str | None = None
    safety_flag: bool
    safety_reason: str | None = None
    value_eur: float
    status: SlotStatus
    is_internal: bool
    internal_kind: InternalKind | None = None
    source_lines: list[str]
    suggested_brands: list[SuggestedBrand]
    blocked_brands: list[BlockedBrand]
    rewrite: SceneRewrite | None = None
    previews: list[SlotPreview]
    still_url: str | None = None  # the unbranded scene still, once made
    available_from: date | None = None
    available_to: date | None = None
    offer_ids: list[int]


class SlotUpdate(BaseModel):
    status: Literal["approved", "rejected"] | None = None
    value_eur: float | None = None


class PreviewRequest(BaseModel):
    brand: str
    variant: PreviewVariant


class PackshotCheck(BaseModel):
    """A brand's product image check: the organization's own image or a shared seed one."""

    brand: str
    has_image: bool


class SceneAnalysis(BaseModel):
    scene_number: int
    heading: str
    text: str
    safety_flag: bool
    safety_reason: str | None = None


class BudgetRecovery(BaseModel):
    budget_eur: float | None = None  # None: no budget set
    covered_eur: float
    approved_slots: int
    percent: float | None = None


class ProductionAnalysis(BaseModel):
    production: Production
    scenes: list[SceneAnalysis]
    slots: list[Slot]
    internal_slots: list[Slot]
    budget_recovery: BudgetRecovery
    characters: list[CharacterSlots] = []
    cast_suggestions: list[CastSuggestion] = []


class PublishResult(BaseModel):
    published_slot_ids: list[int]


# --- The Vault's overview (#136) ----------------------------------------------------------

SlotHold = Literal["none", "reserved", "sold"]


class DealRef(BaseModel):
    """A live deal that lists a slot in Tier 2. `hold` is what the deal does to the slot now;
    `released` marks a Sent or Won deal whose hold was ended by hand in the Vault."""

    offer_id: int
    brand: str
    status: OfferStatus
    created_at: datetime
    hold: SlotHold
    released: bool


class VaultSlot(Slot):
    """A slot with the deals that list it, newest offer first. Archived deals are left out.
    `image_url` is the picture its card shows: the buyer's or a suggested brand's concept
    preview (`image_brand`; `image_kind` says whether that brand is the slot's "buyer" or only
    "suggested"), or the unbranded scene still (`image_kind` "still", `image_brand` null);
    `image_pending` while that picture is being made."""

    deals: list[DealRef]
    image_url: str | None = None
    image_brand: str | None = None
    image_kind: ImageKind | None = None
    image_pending: bool = False


class StatusTotal(BaseModel):
    count: int
    value_eur: float


class VaultTotals(BaseModel):
    """`in_review`: sponsor slots still draft or approved and not flagged unsafe."""

    in_review: StatusTotal
    available: StatusTotal
    reserved: StatusTotal
    sold: StatusTotal


OwnAssetKind = Literal["owned_event", "music_sync"]
# Where a track's categories come from: none yet, read from the lyrics, from the title and
# artist only, or set by hand.
CategoriesSource = Literal["none", "lyrics", "title", "user"]
# A price typed in the app: above 0, finite, at most one million euros.
AssetPrice = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]


class SceneFit(BaseModel):
    """A script scene the production analysis placed an own asset in (an internal slot)."""

    production_id: int
    production_title: str
    scene_number: int
    scene_heading: str
    reason: str | None


class OwnAsset(BaseModel):
    """One of the organization's own assets in the Vault (#138): an event it runs or a
    catalog track. `artist`, `views` and `url` come from the linked video, when there is one.
    `deals` are the live deals that list it in Tier 2 (never a hold: an asset is not
    exclusive); `fits` the scenes it was placed in."""

    id: int
    key: str  # the id saved offers carry in Tier 2's `internal_assets`
    kind: OwnAssetKind
    name: str
    description: str
    price_eur: float
    partners: list[str]
    content_item_id: int | None
    creator_id: int | None
    artist: str | None
    views: int | None
    url: str | None
    theme: str | None
    categories: list[str]
    category_reasons: dict[str, str]  # category → why the song suits it (#141)
    categories_source: CategoriesSource
    deals: list[DealRef]
    fits: list[SceneFit]


class OwnAssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: OwnAssetKind
    name: str = Field(min_length=1)
    description: str = ""
    price_eur: AssetPrice
    partners: list[str] = []  # events only: a competitor of a partner is never offered it
    content_item_id: int | None = None  # tracks only: a YouTube video of a label artist


class OwnAssetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    price_eur: AssetPrice | None = None
    partners: list[str] | None = None
    categories: list[str] | None = None  # tracks only; marks the categories as set by hand


class TrackCandidate(BaseModel):
    """A YouTube video of one of the organization's label artists that is not a track yet."""

    content_item_id: int
    title: str
    artist: str
    views: int | None  # None when the count was never fetched, never 0
    url: str


class VaultOverview(BaseModel):
    totals: VaultTotals
    slots: list[VaultSlot]
    assets: list[OwnAsset] = []  # events first, then catalog tracks


class VaultSlotUpdate(BaseModel):
    """A change to an available slot: a new price, `published: false` to take it out of the
    Vault (back to approved), or both."""

    model_config = ConfigDict(extra="forbid")

    value_eur: Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)] | None = None
    published: Literal[False] | None = None


class SlotRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offer_id: int


# --- Market Radar and pitches ------------------------------------------------------------


class ScanCounts(BaseModel):
    exposures_scanned: int
    campaigns: int
    opportunities: int


class CampaignCreator(BaseModel):
    creator_id: int
    name: str
    avatar_url: str | None = None
    is_roster: bool
    views: int | None  # None: unknown, not 0


class CampaignSummary(BaseModel):
    """LLM schema: a competitor campaign's angle and key messages."""

    angle: str
    key_messages: list[str]


class Campaign(BaseModel):
    id: int
    brand: str
    category: str
    creators: list[CampaignCreator]
    first_seen: date
    last_seen: date
    total_views: int | None  # None: no post has known views
    est_spend_eur: float | None  # None: the spend is unknown, not €0
    est_spend_is_estimate: bool = True
    views_estimated: bool | None = None  # Instagram views from followers × reach rate (#114)
    spend_is_floor: bool = False  # no creator price known: the budget-tier floor (#158)
    brand_is_partner: bool = False  # the brand is a catalog ecosystem partner (#166)
    angle_summary: str
    key_messages: list[str]
    evidence: list[Exposure]


ContactKind = Literal["generic", "person", "agency"]
ContactStatus = Literal["unverified", "verified", "bounced", "opted_out"]
ContactChannel = Literal["email", "form", "phone"]  # the medium, inferred from the value
OpportunityKind = Literal["same_brand", "competitor"]


class BrandContact(BaseModel):
    """One public business contact for a brand, scraped and unverified until a rep says so."""

    id: int
    brand: str
    handles: list[str]  # the brand's Instagram/TikTok accounts, lower case, no `@`
    value: str  # email, phone or contact-form URL
    channel: ContactChannel
    kind: ContactKind
    source_url: str
    found_at: date
    status: ContactStatus


class ContactStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ContactStatus


OutreachAction = Literal["copy_email", "copy_form", "open_form"]


class OutreachCreate(BaseModel):
    """A rep copied a pitch or opened a brand's contact form (#160): the brand was contacted."""

    model_config = ConfigDict(extra="forbid")

    brand: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    action: OutreachAction
    contact_id: int | None = None
    offer_id: int | None = None
    campaign_id: int | None = None


class BrandOutreach(BaseModel):
    """One logged contact with a brand. It is kept per brand, so it outlives Radar rescans."""

    id: int
    brand: str
    channel: Literal["email", "form"]  # email for copy_email, form for the other two
    action: OutreachAction
    created_at: datetime


class LeadEvidence(BaseModel):
    """One suspected ad behind an unconfirmed lead: no paid label, so never in the ledger. A
    creator's stories for the brand on one day are one row, a story series (#161): the row
    shows the first story and lists every item in `content_item_ids`."""

    content_item_id: int  # the first item of the row
    content_item_ids: list[int]  # every item of the row, oldest first; one for a post
    last_posted_at: datetime | None = None  # the last story of a series; None for one item
    creator_id: int
    creator_name: str
    platform: Platform
    is_story: bool
    url: str
    posted_at: datetime
    reason: str | None  # why the Chrome session suspected an ad
    screenshot_url: str | None  # the saved story screenshot, when there is one


class RadarLead(BaseModel):
    """A brand that watchlist creators seem to promote without a paid label (#114). Never a
    campaign, never in the conflict audit, Build or a pitch, until a rep confirms it (#161)."""

    brand: str  # the catalog name, else the contacts file's brand name, else `@handle`
    category: str | None
    creators: list[str]
    first_seen: date
    last_seen: date
    evidence: list[LeadEvidence]  # oldest first
    contact: BrandContact | None = None


# Above any real lead (the largest on the demo data has a handful of items).
MAX_LEAD_ITEMS = 1000


class LeadConfirmRequest(BaseModel):
    """Confirm these items of an unconfirmed lead as paid ads, with the rep's note (#161)."""

    content_item_ids: list[int] = Field(min_length=1, max_length=MAX_LEAD_ITEMS)
    note: str | None = Field(default=None, max_length=500)


class LeadDismissRequest(BaseModel):
    """Hide these items of an unconfirmed lead (#161)."""

    content_item_ids: list[int] = Field(min_length=1, max_length=MAX_LEAD_ITEMS)


class AdWallItem(BaseModel):
    """One paid post or story of an outside creator on the "Ads this week" wall (#165)."""

    exposure: Exposure  # the screenshot is `exposure.evidence_frame_url`
    campaign_id: int | None  # the current campaign that holds it; None before a scan has
    brand_has_contact: bool  # the brand has a usable contact (never opted out or bounced)


class ScorePart(BaseModel):
    """One part of an opportunity's score (#158): `value` 0..1, `points` = weight × value."""

    key: ScorePartKey
    label: str
    value: float
    points: float
    estimated: bool = False  # only on `views`, when the campaign's views are estimated
    unknown: bool = False  # only on `views`, when the views are unknown: value 0 is no real 0


class Opportunity(BaseModel):
    id: int
    campaign_id: int
    campaign_brand: str
    campaign_brand_is_partner: bool
    brand: str
    category: str
    is_active: bool
    budget_tier: BudgetTier
    score: float
    why_now: str
    est_budget_eur: float | None  # the campaign's estimated spend; None when unknown
    # same_brand: pitch the campaign brand itself; competitor: pitch a rival of it (#114).
    kind: OpportunityKind = "competitor"
    # The brand's best contact that is not opted out or bounced; None when there is none.
    contact: BrandContact | None = None
    # The newest logged contact with this brand (#160); None when the brand was never contacted.
    last_outreach: BrandOutreach | None = None
    # The score's six parts (#158); empty for rows saved before #158.
    score_parts: list[ScorePart] = []
    budget_is_floor: bool = False  # est_budget_eur is the budget-tier floor (#158)


class PitchRequest(BaseModel):
    offer_id: int | None = None
    campaign_id: int | None = None
    production_id: int | None = None
    brand: str | None = None


class PitchEmail(BaseModel):
    """A pitch email to a brand, with its best contact."""

    subject: str
    body: str
    evidence_bullets: list[str]
    # The brand's best usable contact (never bounced or opted out); None when there is none.
    contact: BrandContact | None = None


AdRating = Literal["yes", "caution", "no"]
AdReasonKind = Literal[
    "safety_risk", "restricted_paid", "content_flag", "not_checked", "paid_brand"
]
AdReasonLevel = Literal["no", "caution", "favour"]


class AdReason(BaseModel):
    """One brand-safety reason, with its evidence: a post URL and a quote or ledger row."""

    kind: AdReasonKind
    level: AdReasonLevel
    text: str
    post_url: str | None = None
    quote: str | None = None
    exposure_id: int | None = None
    brand: str | None = None


class Momentum(BaseModel):
    """Deterministic: medians of the newest posts against the five before them."""

    score: float  # in [0, 1]
    growth_pct: float
    newest_median_views: int
    previous_median_views: int
    posts_per_week: float | None = None
    comments_to_views: float | None = None
    # Parts of the score that were unknown (left out, not scored as 0).
    unknown: list[Literal["cadence", "engagement"]] = []


class FutureStar(BaseModel):
    creator: CreatorSummary
    platform: Platform
    momentum: Momentum
    rating: AdRating
    reasons: list[AdReason] = []
    in_favour: list[AdReason] = []
    model_checked: bool


NotEnoughReason = Literal["too_few_posts", "no_baseline_views"]


class NotEnoughData(BaseModel):
    creator: CreatorSummary
    posts_count: int
    needed: int
    # `no_baseline_views`: enough posts, but the window before the newest has a median of 0.
    reason: NotEnoughReason = "too_few_posts"


class FutureStars(BaseModel):
    ran_at: datetime | None = None
    recommended: list[FutureStar] = []
    not_recommended: list[FutureStar] = []
    not_enough_data: list[NotEnoughData] = []


ProspectSource = Literal[
    "tiktok_hashtag", "tiktok_search", "youtube_search", "youtube_trending", "influencers_club"
]
ProspectStatus = Literal["new", "shortlisted", "dismissed"]


class ProspectReason(BaseModel):
    """Where Future Stars discovery found a prospect: the seed and the post that proves it."""

    source: ProspectSource
    subject: str  # the hashtag, the query, or "trending"
    evidence_url: str
    seen_on: date


Verdict = Literal["confirmed", "doubtful", "rejected"]
AccountKind = Literal["person", "brand", "fan_page", "repost_page", "unclear"]
# What the posts show: the creator talks to camera, performs a skill, posts personal photos
# and clips, or posts edits set to music. Personal and edits are not content a brand pays for.
ContentStyle = Literal["talks", "performs", "personal", "edits", "unclear"]
# What a brand would not put an ad next to. Any one seen rejects the creator.
AdRisk = Literal[
    "profanity",
    "sexual",
    "violence",
    "drugs",
    "alcohol_tobacco",
    "gambling",
    "politics",
    "hate",
    "dangerous",
    "shock",
]


class ProfileCheck(BaseModel):
    """What a Chrome profile check saw and the verdict code gave it (#168). Every number and
    the verdict come from code: the session only reads the page. None is unknown, never 0."""

    verdict: Verdict
    checked_at: datetime
    followers_seen: int | None = None
    posts_30d: int | None = None  # dated posts in the window; None when no post had a date
    median_views: int | None = None  # of the posts with a view count
    views_ratio: float | None = None  # median views / followers
    reasons: list[str]  # one per rule that fired, with the numbers; empty when confirmed
    account_kind: AccountKind | None = None
    account_kind_reason: str | None = None
    romanian_reason: str | None = None
    content_style: ContentStyle | None = None
    content_style_reason: str | None = None
    ad_risks: list[AdRisk] | None = None  # [] is ad-friendly; None is not checked
    ad_risks_reason: str | None = None
    screenshot_url: str | None = None  # /media/... or None


class Prospect(BaseModel):
    """A new creator Future Stars discovery found: not on the roster or the watchlist."""

    id: int
    name: str
    platform: Platform  # where first found
    handles: Handles
    avatar_url: str | None = None
    followers: int | None = None  # on `platform`; None is unknown, never 0
    country: str | None = None  # ISO alpha-2 when the source gives it
    # "country": a platform gave a Romanian country. "language": an estimate, from the
    # Romanian text of a caption, title or description.
    romanian_by: Literal["country", "language"]
    status: ProspectStatus
    note: str | None = None
    first_seen: date
    last_seen: date
    reasons: list[ProspectReason]  # newest first
    # Follower growth in percent over `growth_months`, on `platform` (Influencers.club).
    # None is unknown, never 0.
    growth_pct: float | None = None
    growth_months: int | None = None
    check: ProfileCheck | None = None  # None: not checked yet


class QueueItem(BaseModel):
    """One prospect for the Chrome profile check session."""

    prospect_id: int
    platform: Platform
    handle: str  # on `platform`, without the '@'
    profile_url: str
    followers_stored: int | None = None  # None is unknown, never 0


class CheckQueue(BaseModel):
    """What "Prepare next" wrote to the queue file for the Chrome session (#168)."""

    prepared_at: datetime
    path: str  # the queue file, relative to the data folder
    prospects: list[QueueItem]  # in list order; not dismissed and not checked yet


class CheckImport(BaseModel):
    """The result of "Load check results": check files stored, and files skipped with why."""

    loaded: int
    skipped: int
    warnings: list[str]  # one per skipped file, with the file name and the reason


class ProspectDiscovery(BaseModel):
    new_prospects: int
    seen_again: int
    skipped_known: int  # roster, watchlist or non-creator
    notes: list[str]
    prospects: list[Prospect]  # not dismissed; most reasons first, then newest


class ShortlistRequest(BaseModel):
    note: str | None = None


# --- Live URL and proof ------------------------------------------------------------------


class AnalyzeUrlRequest(BaseModel):
    url: str


class TranscriptChunk(BaseModel):
    start_sec: int
    text: str


class AudioMention(BaseModel):
    """LLM schema: a brand mentioned in the transcript."""

    brand: str
    is_sponsored: bool
    quote: str
    timestamp_sec: int
    confidence: float


class VisualDetection(BaseModel):
    """LLM schema: a brand seen on one tile of the contact sheet."""

    brand: str
    tile_index: int
    kind: DetectionKind
    description: str
    confidence: float


class TextDetection(BaseModel):
    """A Layer 1 hit in the post's title, description or tags."""

    brand: str
    category: str
    matched_text: str
    confidence: float


AdSource = Literal["paid_flag", "title", "description", "tags", "speech", "screen"]
AdKind = Literal["disclosed", "promotional"]
AdVerdictKind = Literal["ad", "likely_ad", "not_ad"]


class AdEvidence(BaseModel):
    """One piece of evidence that a post advertises a brand, found word for word in the post.
    `timestamp_sec` for speech, `tile_index` for the contact sheet."""

    source: AdSource
    quote: str
    timestamp_sec: int | None = None
    tile_index: int | None = None


class AdBrand(BaseModel):
    """A brand the post advertises. `disclosed`: the post says it is paid; `promotional`: it
    pushes the brand without saying so."""

    brand: str
    in_catalog: bool
    # A roster sponsor (#182): a market brand is in the catalog but can still be added.
    is_roster: bool = False
    kind: AdKind
    evidence: list[AdEvidence]


class AdVerdict(BaseModel):
    """The analyzer's answer to "is this post an ad, and for whom". Set by code, not the
    model."""

    verdict: AdVerdictKind
    reason: str
    brands: list[AdBrand]


class UrlAnalysis(BaseModel):
    id: int
    url: str
    platform: Platform
    title: str | None = None
    transcript: list[TranscriptChunk]
    contact_sheet_url: str | None = None
    audio_mentions: list[AudioMention]
    visual_detections: list[VisualDetection]
    text_detections: list[TextDetection] = []
    exposures: list[Exposure]
    ad: AdVerdict | None = None  # None when the ad check failed
    on_roster: bool = False


class AnalyzeUrlEvent(RunEvent):
    """A `RunEvent`; the final event of `/api/analyze-url` also carries the result."""

    result: UrlAnalysis | None = None


class ProductionAnalyzeEvent(RunEvent):
    """A `RunEvent`; the final `save_slots` event of `/api/productions/{id}/analyze` also
    carries the full analysis."""

    result: ProductionAnalysis | None = None


class ProofRequest(BaseModel):
    offer_id: int
    creator_id: int
    url: str


class MessageCheck(BaseModel):
    message: str
    found: bool
    quote: str | None = None
    timestamp_sec: int | None = None


class SentimentSplit(BaseModel):
    comments: int
    positive: float
    neutral: float
    negative: float


class ProofReport(BaseModel):
    """One proof run on a creator's published post for a Won deal (#131, #41), stored per deal
    and creator. Every figure is the platform's at `checked_at` or comes from `pricing.py`; none
    from a model. `actual_cpm_eur` is the creator's price over the actual views,
    `projected_cpm_eur` over the offer's projected views for the creator (`projected_views`: the
    median per post × the posts in the package, as the deal page shows it); both None without
    views. The actual CPM divides the whole package price by the one checked post's views. The
    sentiment splits are None on TikTok, and when the comments could not be read. `new_exposure`
    is the paid exposure written to the ledger: None when the post is not on the creator's
    channel. `notes` say what was not checked and why."""

    offer_id: int
    creator_id: int
    url: str
    platform: Platform
    checked_at: datetime
    views: int | None
    likes: int | None
    comments: int | None
    projected_views: int
    price_eur: float
    actual_cpm_eur: float | None
    projected_cpm_eur: float | None
    link_found: bool
    code_found: bool
    tracking_quote: str | None
    messages: list[MessageCheck]
    disclosure_found: bool
    disclosure_term: str | None = None
    sponsor_sentiment: SentimentSplit | None = None
    creator_sentiment: SentimentSplit | None = None
    new_exposure: Exposure | None = None
    notes: list[str] = []


CreatorSummary.model_rebuild()
OfferTier.model_rebuild()
Offer.model_rebuild()
