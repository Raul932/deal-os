# Issue #2 — API contract: schemas, stub endpoints, database, pricing config — design

Date: 2026-12-12 · Issue: #2 · Branch: `be/2-schemas-stubs` · Plan: `docs/superpowers/plans/2026-12-12-2-schemas-stubs.md`

## Intent

Fix the contract between backend and frontend in one PR: every response and request shape,
a stub for every endpoint, the organization-scoped database, a seeded demo organization and
the pricing config. After it merges, each later backend issue replaces one handler body with
real code and the frontend's types do not move.

## Goals, non-goals, anti-goals

- **Goals:** the 12 acceptance criteria of #2 (live issue body); shapes complete enough that
  no later phase has to reshape a response the frontend already renders.
- **Non-goals:** any real pipeline logic, `services/pricing.py` formulas (#9), real
  entity/sponsor/creator endpoints (#51, #52), `internal_assets.yaml`, frontend code.
- **Anti-goals:** a mock that can be mistaken for real data; a stub that hard-codes its body
  in Python; a schema file later issues must keep editing (it is a shared file).

## Approaches

| Option | Trade-off | Picked |
|---|---|---|
| A. One router file per resource in `app/api/`, each handler typed with its response model and returning a fixture through one loader | Most files today; each later issue swaps one handler body; request bodies typed | **Yes** |
| B. One table of (method, path, model, fixture) registered in a loop | Least code; every later phase must pull its route out into a real router; request bodies untyped | No |
| C. Mocks served by the frontend, backend ships only schemas | Breaks the lane rule and Gate G0 ("fetched from a stub endpoint") | No |

Database: stdlib `sqlite3` with one DDL string (picked) over SQLModel/SQLAlchemy. The plan
speaks in SQL ("one SQL query", "compute in SQL"), and it adds no dependency.

## Decisions (my calls)

1. **Paths.** The contract table's `DELETE /api/entities` and `PATCH, DELETE /api/sponsors`
   take the row ID in the path: `/api/entities/{entity_id}`, `/api/sponsors/{sponsor_id}`.
   37 operations in total (table below).
2. **`GET` and `POST /api/orgs` are real**, not stubs. The frontend needs a real ID for
   `X-Org-Id`, and a stub `POST` would hand back an ID the header check then rejects.
3. **Org header.** `current_org` reads `X-Org-Id` (integer). Missing → `400`, unknown → `404`,
   not a number → `422`. It is attached once, to the router that holds every scoped resource.
4. **SSE.** FastAPI's built-in `fastapi.sse.EventSourceResponse` (verified on the installed
   0.168). Each event is `data: <RunEvent JSON>`, no named events. A stream ends at the first
   event with `result_id` set, or with `status = "error"`. `/api/analyze-url` has no `GET`
   for its result, so its final event also carries the result (`AnalyzeUrlEvent.result`).
   The four SSE endpoints are `POST`, so the frontend reads them with `fetch`, not
   `EventSource` (which cannot `POST` or send `X-Org-Id`).
5. **Uploads are multipart from day one** (`/api/briefs/parse`, `/api/productions`, the two
   CSV imports), so the request shape does not change when PDF support lands in Phase 2c.
   Needs `python-multipart`.
6. **The two OAuth redirects are not header-scoped.** A browser navigation cannot send
   `X-Org-Id`. `start` takes `creator_id` (the creator implies the organization); `callback`
   takes `code` and `state`. This changes one line of #2's acceptance criteria:
   "…from every `/api` endpoint except `/api/orgs`" becomes "…except `/api/orgs` (list and
   create) and the two OAuth redirects under `/api/connect/youtube/`, which a browser opens
   without custom headers".
7. **Mocks label themselves.** Fixtures use real catalog brands and Script A, but every
   creator name ends in ` (mock)` and every URL points at `example.com` or `placehold.co`.
   No real person is shown with an invented paid deal. A test enforces both rules.
8. **Fixtures tell one story** so screens agree with each other: Brief 3 (Pepsi, €40,000) →
   offer with "Anda Ionescu (mock)" hard-blocked by a paid Coca-Cola post; Script A
   "Weekend la mare" with the same creator cast as ANDA and Pepsi blocked on the beach-party
   slot; a Wolt campaign → Glovo opportunity on the Radar. Stubs ignore path IDs and filters
   and always return the same fixture.
9. **Operation IDs are the handler function names** (`get_offer`, `run_brief`), so
   `frontend/lib/types.ts` has readable `operations[...]` keys.
10. **Pricing values are the plan's placeholders**, marked as such in `pricing.yaml`.
11. **Demo organization:** "Global Records Group" with own brands Global Records (label),
    Selly Media Network (agency), Vidra Productions (production company).
12. **`seed_org` is safe to run twice** (upsert by organization + name), and the API creates
    missing tables at startup so a fresh clone answers `[]` instead of a 500.
13. `schemas.py` also holds the six LLM-only schemas of the plan's Schemas table, so later
    issues do not need to touch the shared file for them.

Limits, noted and left alone: fixture IDs do not match database IDs; `GET /api/orgs/{id}`
stays a stub until #51.

## Routes (37 operations)

All under `/api`. "Scoped" = needs `X-Org-Id`. Status is `200` unless given.

| Module | Method, path | Function | Request | Response | Fixture |
|---|---|---|---|---|---|
| `orgs` | GET `/orgs` | `list_organizations` | — | `list[Organization]` | real |
| | POST `/orgs` (201) | `create_organization` | `OrganizationCreate` | `Organization` | real |
| | GET `/orgs/{org_id}` (scoped) | `get_setup_status` | — | `SetupStatus` | `setup_status` |
| `entities` | GET `/entities` | `list_entities` | — | `list[Entity]` | `entities` |
| | POST `/entities` (201) | `create_entity` | `EntityCreate` | `Entity` | `entity` |
| | DELETE `/entities/{entity_id}` (204) | `delete_entity` | — | none | — |
| `sponsors` | POST `/sponsors/suggest` | `suggest_sponsor` | `SponsorSuggestRequest` | `CompetitorExpansion` | `sponsor_suggestion` |
| | GET `/sponsors` | `list_sponsors` | — | `list[Sponsor]` | `sponsors` |
| | POST `/sponsors` (201) | `create_sponsor` | `SponsorCreate` | `Sponsor` | `sponsor` |
| | PATCH `/sponsors/{sponsor_id}` | `update_sponsor` | `SponsorUpdate` | `Sponsor` | `sponsor` |
| | DELETE `/sponsors/{sponsor_id}` (204) | `delete_sponsor` | — | none | — |
| | POST `/sponsors/import` | `import_sponsors` | form: `file` | `ImportCounts` | `import_counts` |
| `creators` | GET `/creators` | `list_creators` | query `is_roster?` | `list[CreatorSummary]` | `creators` |
| | POST `/creators` (201) | `create_creator` | `CreatorCreate` | `CreatorSummary` | `creator` |
| | POST `/creators/import` | `import_creators` | form: `file` | `ImportCounts` | `import_counts` |
| | POST `/creators/{creator_id}/reindex` | `reindex_creator` | — | `CreatorSummary` | `creator` |
| | GET `/creators/{creator_id}` | `get_creator` | — | `CreatorProfile` | `creator_profile` |
| `briefs` | POST `/briefs/parse` | `parse_brief` | form: `text?`, `file?` (neither → 400) | `ParsedBrief` | `parsed_brief` |
| | POST `/briefs/run` (SSE) | `run_brief` | `BriefRunRequest` | stream of `RunEvent` | `events_brief_run` |
| `offers` | GET `/offers/{offer_id}` | `get_offer` | — | `Offer` | `offer` |
| `productions` | POST `/productions` (201) | `create_production` | form: `file`, `title`, `type`, `budget_eur`, `entity_id?`, `cast` (JSON list of `CastMemberInput`, default `[]`) | `ProductionCreated` | `production_created` |
| | POST `/productions/{production_id}/analyze` (SSE) | `analyze_production` | — | stream of `RunEvent` | `events_production_analyze` |
| | GET `/productions/{production_id}` | `get_production` | — | `ProductionAnalysis` | `production_analysis` |
| | POST `/productions/{production_id}/publish` | `publish_production` | — | `PublishResult` | `publish_result` |
| `slots` | PATCH `/slots/{slot_id}` | `update_slot` | `SlotUpdate` | `Slot` | `slot` |
| | POST `/slots/{slot_id}/preview` | `preview_slot` | `PreviewRequest` | `SlotPreview` | `slot_preview` |
| `vault` | GET `/vault` | `list_vault` | query `category?`, `status?`, `production_id?` | `list[Slot]` | `vault` |
| `radar` | POST `/radar/scan` | `scan_radar` | — | `ScanCounts` | `scan_counts` |
| | GET `/radar/campaigns` | `list_campaigns` | — | `list[Campaign]` | `campaigns` |
| | GET `/radar/opportunities` | `list_opportunities` | — | `list[Opportunity]` | `opportunities` |
| | POST `/radar/opportunities/{opportunity_id}/build` (SSE) | `build_counter_campaign` | — | stream of `RunEvent` | `events_radar_build` |
| | GET `/radar/cooldowns` | `list_cooldowns` | — | `list[Cooldown]` | `cooldowns` |
| `pitches` | POST `/pitches` | `create_pitch` | `PitchRequest` | `PitchEmail` | `pitch_email` |
| `connect` | GET `/connect/youtube/start` (307, unscoped) | `start_youtube_connect` | query `creator_id` | redirect to `/api/connect/youtube/callback?code=mock&state=<creator_id>` | — |
| | GET `/connect/youtube/callback` (307, unscoped) | `finish_youtube_connect` | query `code`, `state` | redirect to `http://localhost:3000/creators/<state>?connected=youtube` | — |
| `analyze_url` | POST `/analyze-url` (SSE) | `analyze_url` | `AnalyzeUrlRequest` | stream of `AnalyzeUrlEvent` | `events_analyze_url` |
| `proof` | POST `/proof` | `create_proof` | `ProofRequest` | `ProofReport` | `proof_report` |

28 fixture files in `contracts/mocks/`, each `<fixture>.json`.

## Models (`backend/app/models/schemas.py`)

Money is `float` euros; timestamps are `datetime`; day-level dates are `date`. `X | None`
fields default to `None`; list fields on request models default to empty.

```python
IndexStatus = Literal["pending", "indexing", "ready", "failed"]
Platform = Literal["youtube", "tiktok", "instagram"]
ExposureType = Literal["paid_ad", "organic_visual", "audio_mention", "safety_risk"]
Severity = Literal["hard_block", "soft_warning", "clean", "prior_partner"]
IntegrationLevel = Literal["subtle", "prop", "hero"]
ProductionType = Literal["film", "youtube_show", "music_video"]
SlotStatus = Literal["draft", "approved", "rejected", "published", "reserved", "sold"]
InternalKind = Literal["music_sync", "owned_event", "cameo"]
EntityKind = Literal["label", "agency", "production_company", "event"]
BudgetTier = Literal["low", "mid", "high"]
AudienceSource = Literal["verified", "estimated"]
OfferSource = Literal["brief", "radar", "production"]
RunStatus = Literal["running", "done", "error"]
PreviewVariant = Literal["subtle", "hero"]
DetectionKind = Literal["logo", "product", "text", "risk"]
Shares = dict[str, float]          # label → share between 0 and 1

# Organizations and setup
Organization        id: int, name: str, slug: str, created_at: datetime
OrganizationCreate  name: str (min length 1)
SetupStatus         organization: Organization, entities_count: int, creators_count: int,
                    sponsors_count: int, creators_indexing: int
Entity              id: int, name: str, kind: EntityKind
EntityCreate        name: str, kind: EntityKind
Sponsor             id: int, brand: str, category: str, competitors: list[str],
                    adjacent_categories: list[str], cooldown_days: int, budget_tier: BudgetTier,
                    age_restriction: str | None, is_ecosystem_partner: bool,
                    name_variants: list[str], notes: str | None
SponsorCreate       brand, category; competitors=[], adjacent_categories=[], cooldown_days=60,
                    budget_tier="mid", age_restriction=None, is_ecosystem_partner=False,
                    name_variants=[], notes=None
SponsorUpdate       every SponsorCreate field, optional (None = leave unchanged)
SponsorSuggestRequest  brand: str
CompetitorExpansion category: str, competitors: list[str], adjacent_categories: list[str],
                    cooldown_days: int, name_variants: list[str]
ImportCounts        created: int, updated: int, skipped: int, errors: list[str]

# Creators and the ledger
Handles             youtube_channel_id, youtube_handle, tiktok_handle, instagram_handle: str | None
CreatorSummary      id: int, name: str, entity_id: int | None, entity_name: str | None,
                    is_roster: bool, handles: Handles, avatar_url: str | None,
                    median_views_10: int | None, comments_to_views: float | None,
                    default_cpm_eur: float | None, audience_source: AudienceSource | None,
                    index_status: IndexStatus, index_error: str | None,
                    paid_exposures_count: int, active_cooldowns_count: int
CreatorCreate       name: str; is_roster=True, entity_id=None, youtube_channel_id=None,
                    youtube_handle=None, tiktok_handle=None, instagram_handle=None, notes=None
Exposure            id: int, creator_id: int, creator_name: str, content_item_id: int | None,
                    brand: str, category: str, exposure_type: ExposureType, platform: Platform,
                    post_url: str, external_id: str | None, posted_at: datetime,
                    timestamp_sec: int | None, evidence_url: str, evidence_frame_url: str | None,
                    matched_text: str | None, confidence: float | None
AudienceEstimate    age_band_shares: Shares, confidence: float, country_shares: Shares,
                    language_mix: Shares, sentiment: float                       # LLM schema
Audience            source: AudienceSource, age_band_shares: Shares, country_shares: Shares,
                    language_mix: Shares, gender_shares: Shares | None,
                    sentiment: float | None, confidence: float | None
Cooldown            creator_id: int, creator_name: str, brand: str, category: str,
                    started_at: date, ends_at: date, days_left: int, exposure_id: int | None
CreatorMetrics      median_views_10: int | None, comments_to_views: float | None,
                    posts_per_week: float | None, content_items_count: int
CreatorProfile      creator: CreatorSummary, metrics: CreatorMetrics,
                    estimated_audience: Audience | None, verified_audience: Audience | None,
                    tone_summary: str | None, exposures: list[Exposure], cooldowns: list[Cooldown]

# Inbound
ParsedBrief         brand: str, category: str, budget_eur: float, target_age_bands: list[str],
                    target_countries: list[str], objectives: list[str],
                    mandatory_messages: list[str], exclusions: list[str], timeline: str | None
BriefRunRequest     brief: ParsedBrief, competitors: list[str] | None   # None = use the catalog
RunEvent            step: str, status: RunStatus, detail: str, result_id: int | None
ScoreParts          audience_fit, engagement_momentum, category_affinity, tone_fit: float | None
Finding             severity: Severity, reason: str, exposure: Exposure | None
InVoiceConcept      title: str, hook: str, format: str, beats: list[str], quoted_snippet_id: str
OfferCreator        creator_id: int, name: str, avatar_url: str | None, entity_name: str | None,
                    match_score: float, score_parts: ScoreParts, severity: Severity,
                    findings: list[Finding], audience: Audience | None, median_views_10: int,
                    cpm_eur: float, price_eur: float, included: bool,
                    concepts: list[InVoiceConcept]
InternalAsset       id: str, kind: InternalKind, name: str, description: str, price_eur: float
OfferTier           creators: list[OfferCreator], slots: list[Slot],
                    internal_assets: list[InternalAsset], total_eur: float
Offer               id: int, source: OfferSource, brand: str, category: str, created_at: datetime,
                    parsed_brief: ParsedBrief, competitors: list[str], cooldown_days: int,
                    tier1: OfferTier, tier2: OfferTier, excluded: list[OfferCreator],
                    share_token: str, source_campaign_id: int | None

# Production and the Vault
CastMemberInput     creator_id: int, character: str | None
CastMember          creator_id: int, name: str, character: str | None
Production          id: int, title: str, type: ProductionType, entity_id: int | None,
                    entity_name: str | None, budget_eur: float, cast: list[CastMember],
                    created_at: datetime
ProductionCreated   production_id: int
Scene               scene_number: int, heading: str, text: str
SceneList           scenes: list[Scene]                                           # LLM schema
SceneOpportunity    scene_number: int, source_lines: list[str], category: str,
                    integration_level: IntegrationLevel, character: str | None,
                    fit_score: int (1–10), fit_reason: str, safety_flag: bool,
                    safety_reason: str | None                                     # LLM schema
SceneRewrite        original_lines: list[str], subtle_lines: list[str], hero_lines: list[str]
SuggestedBrand      brand: str, reason: str, is_affinity: bool
BlockedBrand        brand: str, reason: str, exposure: Exposure | None
SlotPreview         slot_id: int, brand: str, variant: PreviewVariant, image_url: str
Slot                id: int, production_id: int, production_title: str,
                    production_type: ProductionType, scene_number: int, scene_heading: str,
                    category: str, integration_level: IntegrationLevel | None,
                    character: str | None, fit_score: int | None (1–10), fit_reason: str | None,
                    safety_flag: bool, safety_reason: str | None, value_eur: float,
                    status: SlotStatus, is_internal: bool, internal_kind: InternalKind | None,
                    source_lines: list[str], suggested_brands: list[SuggestedBrand],
                    blocked_brands: list[BlockedBrand], rewrite: SceneRewrite | None,
                    previews: list[SlotPreview], available_from: date | None,
                    available_to: date | None, offer_ids: list[int]
SlotUpdate          status: Literal["approved", "rejected"] | None, value_eur: float | None
PreviewRequest      brand: str, variant: PreviewVariant
SceneAnalysis       scene_number: int, heading: str, text: str, safety_flag: bool,
                    safety_reason: str | None
BudgetRecovery      budget_eur: float, covered_eur: float, approved_slots: int, percent: float
ProductionAnalysis  production: Production, scenes: list[SceneAnalysis], slots: list[Slot],
                    internal_slots: list[Slot], budget_recovery: BudgetRecovery
PublishResult       published_slot_ids: list[int]

# Market Radar and pitches
ScanCounts          exposures_scanned: int, campaigns: int, opportunities: int
CampaignCreator     creator_id: int, name: str, avatar_url: str | None, is_roster: bool, views: int
CampaignSummary     angle: str, key_messages: list[str]                           # LLM schema
Campaign            id: int, brand: str, category: str, creators: list[CampaignCreator],
                    first_seen: date, last_seen: date, total_views: int, est_spend_eur: float,
                    angle_summary: str, key_messages: list[str], evidence: list[Exposure]
Opportunity         id: int, campaign_id: int, campaign_brand: str, brand: str, category: str,
                    is_active: bool, budget_tier: BudgetTier, score: float, why_now: str,
                    est_budget_eur: float
PitchRequest        offer_id, campaign_id, production_id: int | None; brand: str | None
PitchEmail          subject: str, body: str, evidence_bullets: list[str]

# Live URL and proof
AnalyzeUrlRequest   url: str
TranscriptChunk     start_sec: int, text: str
AudioMention        brand: str, is_sponsored: bool, quote: str, timestamp_sec: int,
                    confidence: float                                             # LLM schema
VisualDetection     brand: str, tile_index: int, kind: DetectionKind, description: str,
                    confidence: float                                             # LLM schema
UrlAnalysis         id: int, url: str, platform: Platform, title: str | None,
                    transcript: list[TranscriptChunk], contact_sheet_url: str | None,
                    audio_mentions: list[AudioMention],
                    visual_detections: list[VisualDetection], exposures: list[Exposure]
AnalyzeUrlEvent     RunEvent fields + result: UrlAnalysis | None
ProofRequest        offer_id: int, creator_id: int, url: str
MessageCheck        message: str, found: bool, quote: str | None, timestamp_sec: int | None
SentimentSplit      comments: int, positive: float, neutral: float, negative: float
ProofReport         offer_id: int, creator_id: int, url: str, messages: list[MessageCheck],
                    disclosure_found: bool, disclosure_term: str | None,
                    sponsor_sentiment: SentimentSplit, creator_sentiment: SentimentSplit,
                    new_exposure: Exposure
```

## Database (11 tables)

Columns are the feature-structure doc's key fields plus the organization model. `*_json`
columns are `TEXT`; booleans are `INTEGER`; timestamps are ISO-8601 `TEXT`. Every table has
`id INTEGER PRIMARY KEY`; foreign keys are declared and `PRAGMA foreign_keys = ON`.

| Table | Columns after `id` | Unique |
|---|---|---|
| `organizations` | `name`, `slug`, `created_at` | `slug` |
| `entities` | `org_id`, `name`, `kind` | `(org_id, name)` |
| `creators` | `org_id`, `entity_id` (nullable), `name`, `is_roster`, `youtube_channel_id`, `youtube_handle`, `tiktok_handle`, `instagram_handle`, `avatar_url`, `notes`, `median_views_10`, `comments_to_views`, `default_cpm_eur`, `audience_age_json`, `diaspora_json`, `audience_source`, `verified_audience_json`, `tone_summary`, `index_status` (default `'pending'`), `index_error`, `created_at` | `(org_id, name)` |
| `platform_connections` | `creator_id`, `platform`, `connected_by`, `token_ref`, `scopes`, `connected_at`, `last_sync`, `revoked` (default 0) | — |
| `content_items` | `creator_id`, `platform`, `external_id`, `url`, `title`, `caption`, `posted_at`, `views`, `comments_count`, `transcript_summary`, `contact_sheet_path`, `cover_image_url`, `is_sponsored` | `(creator_id, platform, external_id)` |
| `brand_exposures` | `creator_id`, `content_item_id`, `brand`, `category`, `exposure_type`, `severity`, `timestamp_sec`, `evidence_url`, `evidence_frame_path`, `matched_text`, `confidence`, `posted_at` | — |
| `sponsor_catalog` | `org_id`, `brand`, `category`, `competitors_json`, `adjacent_categories_json`, `cooldown_days`, `budget_tier`, `age_restriction`, `is_ecosystem_partner`, `name_variants_json`, `target_audience`, `notes` | `(org_id, brand)` |
| `productions` | `org_id`, `entity_id`, `title`, `type`, `budget_eur`, `cast_json`, `raw_text`, `created_at` | — |
| `placement_slots` | `production_id`, `scene_number`, `scene_heading`, `category`, `integration_level`, `character`, `fit_score`, `fit_reason`, `safety_flag`, `safety_reason`, `value_eur`, `source_lines_json`, `suggested_brands_json`, `blocked_brands_json`, `rewrites_json`, `preview_paths_json`, `is_internal`, `internal_kind`, `status` (default `'draft'`), `available_from`, `available_to` | — |
| `campaigns` | `org_id`, `brand`, `category`, `creator_ids_json`, `first_seen`, `last_seen`, `total_views`, `est_spend_eur`, `angle_summary`, `key_messages_json` | — |
| `offers` | `org_id`, `source`, `brand`, `parsed_brief_json`, `tier1_json`, `tier2_json`, `total_eur`, `share_token`, `created_at` | `share_token` |

## Left to the builder

Handler bodies, SQL statement wording, the exact text inside fixtures beyond the values
pinned in Task 6, test helper names.

