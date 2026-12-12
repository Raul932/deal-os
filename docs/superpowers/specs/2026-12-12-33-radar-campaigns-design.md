# Cluster campaigns and score opportunities (issue #33) — Design

Approved by Raul on 2026-12-12. Plan: `docs/superpowers/plans/2026-12-12-33-radar-campaigns.md`.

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

