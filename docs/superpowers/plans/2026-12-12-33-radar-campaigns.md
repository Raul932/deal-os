# Cluster campaigns and score opportunities (issue #33) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** Market Radar finds rivals' paid creator campaigns in the evidence ledger and turns each competitor of the campaign brand into a ranked, persisted opportunity, served by `POST /api/radar/scan`, `GET /api/radar/campaigns` and `GET /api/radar/opportunities`.

**Architecture:** A LangGraph graph in `graphs/radar.py` (`cluster_campaigns → summarize_campaigns → score_opportunities → save_scan`, each node wrapped in `step()`), run with `invoke` by `run_scan`. The step logic is plain functions with unit tests. `services/radar.py` saves a scan (campaign and opportunity IDs stay stable across re-scans) and reads the feed. Every euro comes from `services/pricing.py`; the LLM writes only the angle and key messages, and code rejects any number in them that is not in the source posts.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, LangGraph 1.3, SQLite, Gemini Flash through `call_llm`.

**Spec:** `docs/superpowers/specs/2026-12-12-33-radar-campaigns-design.md` (the text is in the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-33-radar-campaigns.md` (Task 1 copies this plan there).
**Branch:** `be/33-radar-campaigns` from fresh `main` (local `main` is 1 commit behind `origin/main`: `git switch main && git pull` first).

---

## Design (saved as the spec in Task 1)

### Context: what #33 is and why

Market Radar (Phase 4, H14–H15, gate G4) turns rivals' paid creator campaigns into sales leads. The evidence ledger (`brand_exposures`) already holds every paid post detected on roster and watchlist creators. #33 groups those posts into campaigns, prices and summarises each one, and turns every competitor of the campaign brand into a ranked opportunity. The three radar endpoints serve the feed; they are mocks today (`backend/app/api/radar.py`). #34 (one-click counter-campaign) builds on the opportunity IDs, so they must survive a re-scan.

### Decisions (Raul, 2026-12-12)

1. **Real data:** code and tests first, on fixtures. The last task runs the scan on the real demo org at 90 days and again at 180 days, and writes both results in the issue. Today the demo org has no watchlist creators and only 5 paid exposures, one creator per brand, so 0 campaigns: watchlist creators have to be added and indexed first (by Raul or Dev 2). The real-data criterion is ticked only when ≥ 2 campaigns are hand-checked against their posts.
2. **Shared contract:** `Opportunity.campaign_brand_is_partner: bool` and `Campaign.est_spend_is_estimate: bool = True` are added to `schemas.py`, with the mocks updated and `pnpm types` run. **Raul tells Dev 2 before Task 2 lands.**
3. **Approach B: a LangGraph graph** in `graphs/radar.py`: `cluster_campaigns → summarize_campaigns → score_opportunities → save_scan`, each node wrapped in `step()` like the inbound graph. `POST /radar/scan` runs it with `invoke` and returns `ScanCounts`; the steps' run events are ready for a streamed scan later.
4. The design below was approved by Raul on 2026-12-12.

### My calls (approved with the design)

**Config (`pricing.yaml` + `PricingConfig`):** new keys `campaign_window_days: 90`, `opportunity_active_days: 30`, `opportunity_decay_days: 14`, `budget_tier_weight: { low: 0.5, mid: 0.75, high: 1.0 }` (placeholders, tuned in Phase 6). The gap (21) and the minimum (2) are already there. The script takes `--window-days` to try 180 without editing the file.

**Clustering (pure function, no DB):**
- Input: the org's `paid_ad` exposures (through `creators.org_id`, roster and watchlist) whose post day (`local_day(posted_at)`) is within `campaign_window_days` of today. Several ledger rows for one post and brand (different detectors) count as one post.
- Per brand, posts sorted by day; a new cluster starts where two consecutive posts are more than `campaign_gap_days` apart (exactly 21 days stays together).
- A cluster is a campaign when it has ≥ `campaign_min_creators` distinct creators.

**Per campaign:**
- brand, category (the catalog's category, else the exposures'), creators (`CampaignCreator`, views = sum of that creator's campaign posts), first and last seen, total views (sum over the distinct posts; missing views count 0), evidence (the exposures, through `EXPOSURE_SELECT` + `exposure_from_row`).
- `est_spend_eur` = `offer_total` of `creator_price(median_views_10, creator_cpm(...))` for each creator, counted once per creator. A creator with no `median_views_10` uses the median views of their campaign posts. `est_spend_is_estimate` is always true.
- Angle: Gemini Flash through `call_llm` with the new prompt `campaign_summary.md` → `CampaignSummary`. The model sees the brand and each post's creator, platform, day, title, caption, hashtags and transcript summary; it never sees views or prices. **No LLM numbers:** a dynamic subclass of `CampaignSummary` (the `create_model`/subclass pattern of `_suggestion_schema` in `services/orgs.py`) rejects any number in `angle` or `key_messages` that is not written in the source posts, so `call_llm` retries once. A second failure leaves the angle empty and the scan goes on. Other LLM errors (no key, demo-mode cache miss) fail the scan with 503/502 through `llm_http_errors`.

**Opportunities:**
- One per competitor (catalog `competitors` of the campaign brand). A campaign brand outside the catalog gives none. The competitor's own catalog row gives its name, category and budget tier; a competitor outside the catalog gets the campaign's category and tier `mid`.
- `is_active`: the competitor has a `paid_ad` exposure in the org within `opportunity_active_days`.
- `score = round(total_views / max_views × budget_tier_weight[tier] × e^(−days since the campaign's last post / opportunity_decay_days), 4)`, where max views is the largest campaign of this scan (0 when every campaign has 0 views). The feed is sorted by score, highest first, then by id.
- `campaign_brand_is_partner` = the campaign brand's `is_ecosystem_partner`.
- `est_budget_eur` = the campaign's estimated spend (#34 rounds it to a tier).
- `why_now` is a template filled in code. No LLM text.

**Storage and stable IDs:**
- `campaigns` gets new columns `exposure_ids_json`, `creators_json` (the `CampaignCreator` list at scan time) and `is_current`.
- A new table `opportunities` (`org_id`, `campaign_id`, `brand`, `category`, `is_active`, `budget_tier`, `score`, `why_now`, `est_budget_eur`, `campaign_brand_is_partner`, `UNIQUE (campaign_id, brand)`): the 12th table.
- On a re-scan, a new cluster takes the ID of the org's existing campaign of the same brand that shares an exposure with it. Opportunities upsert on `(campaign_id, brand)`, so their IDs stay too. A campaign that no longer exists is deleted with its opportunities; if an offer refers to it (`offers.source_campaign_id`, from #34) it is kept with `is_current = 0` and hidden from the feed. One transaction.
- `GET /radar/campaigns` (newest `last_seen` first) and `GET /radar/opportunities` read only `is_current` rows of the org in `X-Org-Id`.

**Code layout:** `graphs/radar.py` (pure steps, state, graph, `run_scan`), `services/radar.py` (draft types, save and read, like `services/offers.py`), `api/radar.py` (three real routes; cooldowns and build stay mocked for #35/#34), `scripts/cluster_campaigns.py`, `prompts/campaign_summary.md`.

### Non-goals

The counter-campaign build (#34), pitches and the cooldown list (#35), the radar UI (#36), finding or adding watchlist creators, a streamed scan endpoint.

### Acceptance criteria → tasks

| AC (issue #33) | Task |
|---|---|
| Unit tests for `cluster_campaigns`: one campaign within 21 days; > 21 days splits; 1 creator is not a campaign; older than 90 days ignored; gap and minimum from `pricing.yaml` | 1, 3 |
| Each campaign has brand, category, creators, first/last seen, total views, estimated spend (sum of creator price formula, marked estimate); angle from `CampaignSummary` with no LLM-written number | 2, 4 |
| One opportunity per competitor, active when it has a paid exposure in the last 30 days | 5 |
| Unit test of the opportunity score against a hand calculation; feed sorted by it | 5, 6 |
| Opportunity of an ecosystem-partner campaign brand is flagged | 2, 5 |
| `POST /api/radar/scan` re-clusters and returns counts; GETs return only the org's rows | 6, 7 |
| On real data ≥ 2 real campaigns from watchlist data, hand-checked; a 180-day window is written in the issue | 8, 9 |

---

## Global Constraints

- Python only through `uv run` from `backend/`. No new dependencies.
- Every LLM call goes through `call_llm` (validated JSON, one retry, cached under `data/cache/`). Tests never reach a real LLM (`conftest.py` `NoLlm`); inject a fake `ModelClient`.
- No LLM arithmetic: every euro figure comes from `services/pricing.py`; `why_now` is filled in code.
- Every query is filtered by the org (`creators.org_id`, `campaigns.org_id`, `opportunities.org_id`).
- Shared files touched: `backend/app/models/schemas.py`, `contracts/mocks/campaigns.json`, `contracts/mocks/opportunities.json` (Task 2). Run `pnpm types` and commit `contracts/openapi.json` + `frontend/lib/types.ts` in the same commit.
- `pnpm check:be` green after every task; `pnpm check` before the PR. Pyright strict: narrow `# pyright: ignore[rule]` on LangGraph calls, as in `graphs/inbound.py`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **One post found by two detectors** (two ledger rows, same `content_item_id` and brand): it counts once, in views and in the creator count. Test in Task 3 (`test_two_detectors_on_one_post_count_once`).
2. **A re-scan after a new post joins a campaign:** the campaign and its opportunities keep their IDs (#34 links to them). Test in Task 6 (`test_rescan_keeps_campaign_and_opportunity_ids`).
3. **Missing numbers:** a post with `views` NULL counts 0; a creator with no `median_views_10` is priced on the median of their campaign posts. Test in Task 4 (`test_spend_falls_back_to_post_median_and_null_views_count_zero`).
4. **A campaign brand that is not (or no longer) in the catalog:** the campaign is listed, it has no opportunities, nothing crashes; every campaign at 0 views gives score 0, not a division by zero. Tests in Task 5 (`test_brand_outside_catalog_has_no_opportunities`, `test_zero_max_views_scores_zero`).
5. **Timestamps in both stored formats** (`2026-12-09T16:33:30.000Z` and `2026-11-21T23:11:38Z`) and the boundary: exactly 21 days apart stays one campaign, 22 splits. Test in Task 3 (`test_gap_of_exactly_21_days_stays_one_campaign`).

---

### Task 1: Branch, spec, plan and config keys

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-33-radar-campaigns-design.md`, `docs/superpowers/plans/2026-12-12-33-radar-campaigns.md`
- Modify: `backend/config/pricing.yaml`, `backend/app/config.py`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Produces: `PricingConfig.campaign_window_days: int`, `.opportunity_active_days: int`, `.opportunity_decay_days: int`, `.budget_tier_weight: dict[str, float]`.

- [ ] **Step 1:** `git switch main && git pull && git switch -c be/33-radar-campaigns`. Save the "Design" section of this plan as the spec file and this whole plan as the plan file.
- [ ] **Step 2: Failing test.** In `test_config.py` rename `test_pricing_yaml_has_the_eight_keys` → `test_pricing_yaml_has_the_twelve_keys` and add `"campaign_window_days", "opportunity_active_days", "opportunity_decay_days", "budget_tier_weight"` to the set. In `test_load_pricing_values` add:

```python
    assert (p.campaign_window_days, p.opportunity_active_days, p.opportunity_decay_days) == (90, 30, 14)
    assert p.budget_tier_weight == {"low": 0.5, "mid": 0.75, "high": 1.0}
```
- [ ] **Step 3:** `cd backend && uv run pytest tests/test_config.py -v` → FAIL (keys missing).
- [ ] **Step 4:** Add to `pricing.yaml` (after `campaign_min_creators`, with a comment "# Market Radar: campaign window, active window and score decay in days; opportunity weight per budget tier"):

```yaml
campaign_window_days: 90
opportunity_active_days: 30
opportunity_decay_days: 14
budget_tier_weight: { low: 0.5, mid: 0.75, high: 1.0 }
```
and the four fields to `PricingConfig`.
- [ ] **Step 5:** `uv run pytest tests/test_config.py -v` → PASS; `pnpm check:be` green.
- [ ] **Step 6:** Commit `docs/`, `pricing.yaml`, `config.py`, `test_config.py`: "Radar config keys, spec and plan (#33)".

### Task 2: Contract fields (shared files, Raul has told Dev 2)

**Files:**
- Modify: `backend/app/models/schemas.py`, `contracts/mocks/campaigns.json`, `contracts/mocks/opportunities.json`
- Generated: `contracts/openapi.json`, `frontend/lib/types.ts`
- Test: `backend/tests/test_schemas.py`

**Interfaces:**
- Produces: `Campaign.est_spend_is_estimate: bool = True` (after `est_spend_eur`), `Opportunity.campaign_brand_is_partner: bool` (after `campaign_brand`, required).

- [ ] **Step 1: Failing test** in `test_schemas.py`:

```python
def test_campaign_spend_is_marked_estimate_and_opportunity_has_partner_flag() -> None:
    assert Campaign.model_fields["est_spend_is_estimate"].default is True
    assert Opportunity.model_fields["campaign_brand_is_partner"].is_required()
```
- [ ] **Step 2:** `uv run pytest tests/test_schemas.py -v` → FAIL.
- [ ] **Step 3:** Add the two fields. In the mocks: every campaign gets `"est_spend_is_estimate": true`; every opportunity gets `"campaign_brand_is_partner": false` (neither Wolt nor Vodafone is a partner in `brands.csv`).
- [ ] **Step 4:** `pnpm types` (repo root), then `pnpm check:be` → PASS (`test_contract.py` validates the mocks).
- [ ] **Step 5:** Commit schemas, both mocks, `contracts/openapi.json`, `frontend/lib/types.ts`: "Radar contract: spend estimate marker and partner flag (#33)".

### Task 3: Load paid posts and `cluster_campaigns`

**Files:**
- Create: `backend/app/graphs/radar.py`
- Test: `backend/tests/test_radar.py`

**Interfaces:**
- Consumes: `local_day` (`services/creators.py`), `PricingConfig`.
- Produces (in `graphs/radar.py`):

```python
@dataclass(frozen=True)
class PaidPost:
    content_item_id: int
    exposure_ids: tuple[int, ...]   # every paid ledger row of this post and brand
    creator_id: int
    brand: str
    category: str
    day: date                        # local_day(posted_at)
    views: int                       # content_items.views, NULL → 0

@dataclass(frozen=True)
class Cluster:
    brand: str
    posts: tuple[PaidPost, ...]      # sorted by (day, content_item_id)
    # property creator_ids -> frozenset[int]; first_day / last_day -> date

def load_paid_posts(conn: sqlite3.Connection, org_id: int) -> list[PaidPost]: ...
def cluster_campaigns(posts: Sequence[PaidPost], today: date, cfg: PricingConfig) -> list[Cluster]: ...
```
`load_paid_posts`: all `paid_ad` rows joined to the org's creators and their `content_items`, grouped in Python by `(content_item_id, brand)`. `cluster_campaigns`: keep posts with `today - day <= cfg.campaign_window_days` and `day <= today`; per brand sort, split where the next day − previous day `> cfg.campaign_gap_days`; return only clusters with `len(creator_ids) >= cfg.campaign_min_creators`, ordered by `(brand, first_day)`.

- [ ] **Step 1: Failing tests** in `test_radar.py`. `TODAY = date(2026, 12, 12)`; a helper `post(creator_id, day_offset, brand="Wolt", views=1000, item=None) -> PaidPost` builds posts in memory; `cfg = load_pricing()`. Reuse `tests/test_inbound.py` `add_exposure`/`add_post` for the DB tests.
  - `test_two_creators_within_21_days_make_one_campaign`: posts by creators 1 and 2 at days −10 and −3 → one `Cluster`, `creator_ids == {1, 2}`.
  - `test_gap_over_21_days_splits`: creators 1, 2 at −60, −55 and creators 3, 4 at −30, −25 → two clusters, `{1, 2}` and `{3, 4}`.
  - `test_gap_of_exactly_21_days_stays_one_campaign`: days −30 and −9 → one cluster; −31 and −9 → none (each side has 1 creator).
  - `test_single_creator_is_not_a_campaign`: three posts by creator 1 → `[]`.
  - `test_posts_older_than_window_are_ignored`: creators 1 at −91, 2 at −80 → `[]`; with `cfg.model_copy(update={"campaign_window_days": 180})` → one cluster.
  - `test_gap_and_minimum_come_from_config`: `cfg.model_copy(update={"campaign_gap_days": 5, "campaign_min_creators": 3})` changes the results of the first test (−10/−3 → `[]`).
  - `test_two_detectors_on_one_post_count_once` (DB): two `brand_exposures` rows on one content item (detectors `layer1_text`, `layer2_audio`) → `load_paid_posts` returns one `PaidPost` with both ids.
  - `test_load_paid_posts_reads_only_the_org_and_paid_rows` (DB): an `organic_visual` row and another org's paid row are not returned; `posted_at` values `"2026-12-09T16:33:30.000Z"` and `"2026-11-21T23:11:38Z"` both parse.
- [ ] **Step 2:** `uv run pytest tests/test_radar.py -v` → FAIL (module missing).
- [ ] **Step 3:** Implement the dataclasses and both functions.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green.
- [ ] **Step 5:** Commit: "Radar: load paid posts and cluster campaigns (#33)".

### Task 4: Campaign facts, spend and the angle summary

**Files:**
- Create: `backend/app/services/radar.py` (draft types only in this task), `backend/app/prompts/campaign_summary.md`
- Modify: `backend/app/graphs/radar.py`
- Test: `backend/tests/test_radar.py`

**Interfaces:**
- Consumes: `Cluster`, `PaidPost`; `creator_cpm`, `creator_price`, `offer_total` (`services/pricing.py`); `find_sponsor` (`services/orgs.py`); `call_llm`, `LlmValidationError`, `ModelClient`.
- Produces (in `services/radar.py`):

```python
@dataclass
class CampaignDraft:
    brand: str
    category: str
    creators: list[CampaignCreator]   # ordered by views desc, then name
    first_seen: date
    last_seen: date
    total_views: int
    est_spend_eur: float
    exposure_ids: list[int]           # sorted
    angle_summary: str = ""
    key_messages: list[str] = field(default_factory=list[str])
```
- Produces (in `graphs/radar.py`):

```python
def creator_spend(median_views_10: int | None, default_cpm_eur: float | None,
                  post_views: Sequence[int], cfg: PricingConfig) -> float: ...
def describe_campaign(conn: sqlite3.Connection, org_id: int, cluster: Cluster, cfg: PricingConfig) -> CampaignDraft: ...
def summary_source(conn: sqlite3.Connection, draft: CampaignDraft) -> str: ...
def summarize_campaign(source: str, brand: str, client: ModelClient) -> CampaignSummary: ...
```
`creator_spend`: views = `median_views_10` if not None else `int(statistics.median(post_views))` (0 if empty); `creator_price(views, creator_cpm(views, default_cpm_eur, cfg))`. `describe_campaign`: `est_spend_eur = offer_total(creator_spend(...) for each creator)`; category = `find_sponsor(...).category` if the brand is in the catalog, else the most common post category. `summary_source`: one block per distinct post, ordered by day: `"<creator name> · <platform> · <day>\n<title>\n<caption>\n#tags\n<transcript_summary>"` (empty parts left out, caption cut to 600 chars). No views or prices. `summarize_campaign`: `call_llm("campaign_summary", f"Brand: {brand}\n\n{source}", _summary_schema(source), client=client)`; on `LlmValidationError` returns `CampaignSummary(angle="", key_messages=[])`. `_summary_schema(source)` subclasses `CampaignSummary` with a `model_validator(mode="after")` that raises when a number token (regex `\d[\d.,]*\d|\d`) in `angle` or any key message is not a substring of `source`, and when `len(key_messages) > 3`.

Prompt `campaign_summary.md` (from prep-pack, `offer` dropped because the schema has no such field):

```
You receive captions and transcript summaries from several creators' paid posts for one brand.
Summarize the campaign as JSON: angle (one sentence: what the campaign promises and to whom) and
key_messages (at most 3 short phrases or hashtags the posts repeat, copied as written).
Write no number unless it appears verbatim in the posts. Do not estimate reach, views or spend;
those are computed elsewhere.
```

- [ ] **Step 1: Failing tests** (use `FakeClient` from `tests/test_llm.py`):
  - `test_campaign_facts`: 3 posts (creator A 400k + 100k views, creator B 300k), A `median_views_10=200_000`, B `median_views_10=60_000`, `default_cpm_eur=None` → `total_views == 800_000`; `creators` views `[500_000, 300_000]`; `est_spend_eur == offer_total([creator_price(200_000, 10), creator_price(60_000, 10)]) == 2600.0` (both mid tier, CPM 10); first/last seen are the posts' days; `exposure_ids` sorted.
  - `test_spend_falls_back_to_post_median_and_null_views_count_zero`: creator with `median_views_10` NULL and posts of 10_000 and NULL views → that creator's spend `== creator_price(5_000, 8)` (micro tier), total views 10_000.
  - `test_category_comes_from_catalog`: catalog Wolt = `food_delivery`, exposures say `other` → draft category `food_delivery`.
  - `test_summary_source_has_no_views`: source contains the caption and creator name, not `"400000"`.
  - `test_summary_rejects_numbers_not_in_posts`: fake answers `{"angle":"Delivery in 15 minutes","key_messages":[]}` then `{"angle":"Fast delivery","key_messages":["#adorpeWolt"]}` → result angle `"Fast delivery"`, two calls.
  - `test_summary_keeps_numbers_from_posts`: source contains `"20 de minute"`, answer angle `"Food in 20 minutes"` → accepted in one call.
  - `test_summary_twice_invalid_leaves_angle_empty`: two answers with a foreign number → `CampaignSummary(angle="", key_messages=[])`.
- [ ] **Step 2:** Tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green.
- [ ] **Step 5:** Commit: "Radar: campaign facts, estimated spend and angle summary (#33)".

### Task 5: Opportunities and the score

**Files:**
- Modify: `backend/app/services/radar.py`, `backend/app/graphs/radar.py`
- Test: `backend/tests/test_radar.py`

**Interfaces:**
- Produces (in `services/radar.py`):

```python
@dataclass(frozen=True)
class OpportunityDraft:
    campaign_index: int        # index into the scan's list[CampaignDraft]
    brand: str
    category: str
    is_active: bool
    budget_tier: BudgetTier
    score: float
    why_now: str
    est_budget_eur: float
    campaign_brand_is_partner: bool
```
- Produces (in `graphs/radar.py`):

```python
def opportunity_score(campaign_views: int, max_views: int, budget_tier: BudgetTier,
                      days_since_last_post: int, cfg: PricingConfig) -> float: ...
def score_opportunities(conn: sqlite3.Connection, org_id: int, drafts: Sequence[CampaignDraft],
                        paid: Sequence[PaidPost], today: date, cfg: PricingConfig) -> list[OpportunityDraft]: ...
```
`opportunity_score`: `0.0` when `max_views == 0`, else `round(campaign_views / max_views * cfg.budget_tier_weight[budget_tier] * math.exp(-days_since_last_post / cfg.opportunity_decay_days), 4)`. `score_opportunities`: for each draft whose brand `find_sponsor` finds, each name in its `competitors` (deduped by `fold`): competitor row via `find_sponsor` (name, category, tier) or fallback (raw name, campaign category, `"mid"`); `is_active` = any `PaidPost` of that brand (fold-compared) with `0 <= (today - day).days <= cfg.opportunity_active_days`; `est_budget_eur = draft.est_spend_eur`; result sorted by `(-score, campaign_index, brand)`. `why_now`:

```python
f"{c.brand} ran paid posts with {len(c.creators)} creators from {c.first_seen} to {c.last_seen}; "
+ (f"{brand} is also running paid posts" if active
   else f"{brand} has no paid post in the last {cfg.opportunity_active_days} days")
```

- [ ] **Step 1: Failing tests** (catalog rows through `add_sponsor` + `SponsorCreate`, as in `test_inbound_graph.py`):
  - `test_score_matches_hand_calculation`: `opportunity_score(1_500_000, 2_000_000, "mid", 7, cfg) == 0.3412` (0.75 × 0.75 × e^−0.5 = 0.341173…).
  - `test_one_opportunity_per_competitor`: Wolt (competitors Glovo, Bolt Food, Uber Eats; Glovo and Bolt Food in the catalog, Uber Eats not) → three drafts; Uber Eats has `category == "food_delivery"`, `budget_tier == "mid"`.
  - `test_competitor_with_recent_paid_post_is_active`: Glovo paid post 12 days ago → active; Bolt Food paid post 31 days ago → not active.
  - `test_partner_campaign_brand_is_flagged`: campaign brand eMAG with `is_ecosystem_partner=True` → every opportunity has `campaign_brand_is_partner`; a Wolt campaign's do not.
  - `test_opportunities_sorted_by_score`: two campaigns (2M views 3 days ago, 500k views 3 days ago) → the bigger campaign's opportunities come first and scores are non-increasing.
  - `test_brand_outside_catalog_has_no_opportunities`: campaign brand `"Notino"` not in the catalog → `[]`.
  - `test_zero_max_views_scores_zero`: every campaign 0 views → all scores `0.0`.
  - `test_why_now_has_code_numbers`: why_now equals the template text for a known draft.
- [ ] **Step 2:** Tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green.
- [ ] **Step 5:** Commit: "Radar: opportunities and the opportunity score (#33)".

### Task 6: Storage with stable IDs, and the feed readers

**Files:**
- Modify: `backend/app/models/db.py`, `backend/app/services/radar.py`
- Test: `backend/tests/test_db.py`, `backend/tests/test_radar_store.py` (create)

**Interfaces:**
- Produces (in `services/radar.py`):

```python
def save_scan(conn: sqlite3.Connection, org_id: int, drafts: Sequence[CampaignDraft],
              opportunities: Sequence[OpportunityDraft]) -> list[int]: ...   # campaign id per draft
def list_campaigns(conn: sqlite3.Connection, org_id: int, media_base: str) -> list[Campaign]: ...
def list_opportunities(conn: sqlite3.Connection, org_id: int) -> list[Opportunity]: ...
```
DB: `campaigns` gets `exposure_ids_json TEXT NOT NULL DEFAULT '[]'`, `creators_json TEXT NOT NULL DEFAULT '[]'`, `is_current INTEGER NOT NULL DEFAULT 1` (in `SCHEMA` and in `ADDED_COLUMNS`). New table after `campaigns` in `SCHEMA` and `TABLES`:

```sql
CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0,
    budget_tier TEXT NOT NULL DEFAULT 'mid',
    score REAL NOT NULL,
    why_now TEXT NOT NULL,
    est_budget_eur REAL NOT NULL,
    campaign_brand_is_partner INTEGER NOT NULL DEFAULT 0,
    UNIQUE (campaign_id, brand)
);
```
`save_scan` (one transaction): for each draft, reuse the id of an org campaign with the same brand whose `exposure_ids_json` shares an id with the draft and is not already taken in this scan; else insert. Update every column, `is_current = 1`. Old campaigns not matched: delete their opportunities; delete the campaign unless `offers.source_campaign_id` refers to it, then set `is_current = 0`. Opportunities: upsert on `(campaign_id, brand)` (`ON CONFLICT DO UPDATE`), then delete each saved campaign's opportunities whose brand is not in this scan. `list_campaigns`: `is_current = 1`, ordered by `last_seen DESC, id`; evidence = `EXPOSURE_SELECT + " WHERE b.id IN (...)"` mapped with `exposure_from_row(r, media_base)`, ordered by `posted_at`. `list_opportunities`: joins its current campaign for `campaign_brand`, ordered by `score DESC, id`.

- [ ] **Step 1: Failing tests.** `test_db.py`: rename to `test_creates_the_twelve_tables`, add `"opportunities"` after `"campaigns"` in the expected tuple, add `"opportunities"` to the org-scoped parametrize list. `test_radar_store.py` (drafts built directly, exposures via `tests/test_inbound.py` `add_exposure`):
  - `test_save_and_list_round_trip`: one draft + two opportunity drafts → `list_campaigns` returns a `Campaign` with the draft's fields, `est_spend_is_estimate is True`, evidence = the exposures; `list_opportunities` ordered by score with `campaign_brand` set.
  - `test_rescan_keeps_campaign_and_opportunity_ids`: save, then save a draft with one more exposure id plus the same opportunity brands → same campaign id and same opportunity ids.
  - `test_rescan_drops_gone_campaign_and_its_opportunities`: second scan with no drafts → both lists empty, rows deleted.
  - `test_campaign_referenced_by_offer_is_kept_hidden`: an `offers` row with `source_campaign_id` → after an empty scan the row still exists with `is_current = 0` and is not listed.
  - `test_lists_only_the_orgs_rows`: scans saved for two orgs → each list has only its org's rows.
- [ ] **Step 2:** Tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green.
- [ ] **Step 5:** Commit: "Radar: save scans with stable IDs and read the feed (#33)".

### Task 7: The radar graph and the three endpoints

**Files:**
- Modify: `backend/app/graphs/radar.py`, `backend/app/api/radar.py`
- Test: `backend/tests/test_radar_graph.py`, `backend/tests/test_radar_api.py` (create)

**Interfaces:**
- Consumes: `step`, `StepFailed`, `Update` (`graphs/events.py`); everything above; `llm_http_errors`, `fast_llm`, `CurrentOrg`, `Db` (`api/deps.py`); `today()` (`api/creators.py`).
- Produces (in `graphs/radar.py`):

```python
STEPS = ("cluster_campaigns", "summarize_campaigns", "score_opportunities", "save_scan")
class RadarState(TypedDict): org_id: int; today: date; llm: ModelClient; cfg: PricingConfig;
    paid: list[PaidPost]; clusters: list[Cluster]; drafts: list[CampaignDraft];
    opportunities: list[OpportunityDraft]; counts: ScanCounts
def build_radar_graph() -> CompiledStateGraph[Any, Any, Any, Any]: ...
def run_scan(org_id: int, today: date, llm: ModelClient, cfg: PricingConfig | None = None) -> ScanCounts: ...
```
Nodes open their own connection (`with closing(connect())`, as in inbound). `cluster_campaigns` node: `load_paid_posts` + `cluster_campaigns`; `summarize_campaigns`: `describe_campaign` + `summarize_campaign` per cluster; `score_opportunities`; `save_scan` node calls `save_scan` and sets `counts = ScanCounts(exposures_scanned=<ledger ids of paid posts inside the window>, campaigns=len(drafts), opportunities=len(opportunities))`. Detail strings, e.g. `"2 campaigns from 14 paid posts"`, `"4 opportunities, top Glovo 0.91"`. `run_scan` calls `build_radar_graph().invoke(state)` and returns `counts` (the `step()` writer is a no-op outside a custom stream; if LangGraph 1.3 raises there instead, drain `graph.stream(state, stream_mode=["custom", "values"])` and take the last values chunk); on `StepFailed` it re-raises the step's `__cause__` (so `LlmError` reaches `llm_http_errors`). API: `POST /radar/scan` (sync, `CurrentOrg`, `llm: ModelClient = Depends(fast_llm)`, inside `llm_http_errors()`), `GET /radar/campaigns` (`request.base_url` as media base), `GET /radar/opportunities`. Cooldowns and build stay mocked.

- [ ] **Step 1: Failing tests.**
  - `test_radar_graph.py::test_run_scan_end_to_end`: catalog Wolt (competitors Glovo, Bolt Food), Glovo; 2 creators with Wolt paid posts 10 and 4 days ago; fake LLM answer `{"angle":"Late-night food","key_messages":["#adorpeWolt"]}` → `ScanCounts(exposures_scanned=2, campaigns=1, opportunities=2)` and `list_campaigns` shows the angle.
  - `test_run_scan_surfaces_llm_errors`: a client whose `generate` raises `LlmConfigError` → `run_scan` raises `LlmConfigError` (not `StepFailed`).
  - `test_radar_api.py` (override `fast_llm` with the fake through `app.dependency_overrides`): `test_scan_then_feed` (POST counts, GET campaigns has `est_spend_is_estimate`, GET opportunities sorted by score), `test_feed_is_org_scoped` (second org gets `[]` from both GETs after the first org's scan), `test_scan_without_key_is_503` (`LlmConfigError` client → 503), `test_scan_requires_org_header` (400).
- [ ] **Step 2:** Tests FAIL.
- [ ] **Step 3:** Implement the graph, `run_scan` and the routes.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green (`dump_openapi` unchanged: response models are the same).
- [ ] **Step 5:** Commit: "Radar: scan graph and the campaign and opportunity endpoints (#33)".

### Task 8: `scripts/cluster_campaigns.py`

**Files:**
- Create: `backend/scripts/cluster_campaigns.py`
- Test: `backend/tests/test_cluster_campaigns_cli.py`

**Interfaces:**
- Consumes: `run_scan`, `list_campaigns`, `list_opportunities`, `get_org_by_slug`, `slugify`, `DEMO_ORG_NAME`, `client_for`, `load_pricing`.
- Produces: `main(argv: Sequence[str] | None = None) -> int`. Args: `--org` (default demo org slug), `--window-days N` (overrides `campaign_window_days` via `model_copy`). Prints the counts, then per campaign: `brand · category · first_seen → last_seen · N creators · total views · est. €spend (estimate)`, the angle, and one line per evidence post (`creator · platform · day · post_url`); then each opportunity (`score · brand · active/inactive · partner warning`). Exit 1 for an unknown org or an `LlmError` (message printed, never a key). Docstring follows `scripts/audience.py` ("Run from backend: uv run python -m scripts.cluster_campaigns [--org SLUG] [--window-days 180]").

- [ ] **Step 1: Failing tests:** `test_cli_prints_campaigns_and_post_urls` (monkeypatch `scripts.cluster_campaigns.client_for` to the fake; `DATA_DIR` = tmp; seeded org + posts as in Task 7 → exit 0, output has the brand, `(estimate)` and both post URLs); `test_cli_window_days_override` (posts 120 days old: default → 0 campaigns; `--window-days 180` → 1); `test_cli_unknown_org_exits_1`.
- [ ] **Step 2:** Tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests PASS; `pnpm check:be` green.
- [ ] **Step 5:** Commit: "Radar: cluster_campaigns script for the hand check (#33)".

### Task 9: Real data, the issue and the PR

Precondition: watchlist creators (for example the #adorpeWolt creators) have been added to the demo org and indexed (Raul or Dev 2). If they are not there yet, run Steps 1–2 anyway, record the result, and leave the real-data criterion unticked.

- [ ] **Step 1:** `cd backend && uv run python -m scripts.cluster_campaigns`: save the output.
- [ ] **Step 2:** `uv run python -m scripts.cluster_campaigns --window-days 180`: save the output.
- [ ] **Step 3:** Hand-check each campaign: open every evidence post URL and confirm it is a paid post for the brand, by that creator, on that day. Note any wrong row.
- [ ] **Step 4:** `gh issue comment 33` with both runs (counts, campaigns, creators, dates, the check result) and, if the 180-day window was needed, say so. Tick the issue's checklist and criteria that passed (`gh issue edit 33 --body-file ...`, editing only this issue).
- [ ] **Step 5:** `pnpm check` (repo root) green. `git push -u origin be/33-radar-campaigns`; `gh pr create` with "Closes #33", the criteria ticked in the template, a note that `schemas.py` and the mocks changed (Dev 2 informed), and the PR footer `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 6:** `gh pr checks --watch` until `backend`, `frontend` and `contract` are green; fix and push if red. Then stop and report the PR link. Do not merge.

## Verification (end to end)

- `pnpm check` green (ruff, pyright strict, pytest, frontend, contract freshness).
- `pnpm dev`, then `curl -X POST -H "X-Org-Id: 1" localhost:8000/api/radar/scan` returns real counts; `GET /api/radar/campaigns` and `/api/radar/opportunities` with `X-Org-Id: 1` show the same campaigns the script printed; with `X-Org-Id: 4` they show only org 4's rows.
- Run the scan twice: the campaign and opportunity IDs are unchanged.
