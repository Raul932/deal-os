# One-click counter-campaign (issue #34) — Design

Implementation plan: `docs/superpowers/plans/2026-12-12-34-counter-campaign.md`.

## Context

Market Radar (#33) finds rivals' paid creator campaigns and turns every competitor of the campaign brand into a scored opportunity. #34 is the "Build counter-campaign" button: one click gives the competitor an offer, sized like the rival's campaign and aimed at the same audience, without the creators the rival just used. Gate G4 / AC-09: a counter-campaign builds in under 60 s with the rival's creators blocked. The endpoint is a mock today (`backend/app/api/radar.py`, `mock_events("events_radar_build")`).

## Decisions (Raul, 2026-12-12)

1. **Approach:** reuse the inbound graph with a swappable first step (`build_synthetic_brief` in place of `parse_brief`). A separate counter graph that copied the inbound wiring was rejected: it would drift once #18 (Tier 2) and #56 (concepts) change the inbound run.
2. **Budget:** a euro ladder in `pricing.yaml`, `counter_budget_steps: [5000, 10000, 25000, 50000, 100000]` (placeholders, tuned in Phase 6). The budget is the smallest step ≥ the rival's estimated spend. Above the top step, it is the spend rounded up to the next multiple of the top step. A spend of 0 gives the first step.
3. **"Differentiate from" hint:** concepts don't exist yet (#56), so the rival's angle goes into the synthetic brief's `objectives` as `Differentiate from <rival>'s angle: <angle>`. It is saved with the offer, and #56 reads it from the brief. No shared-schema change.
4. **Blocking:** every creator of the rival's campaign is blocked, roster and watchlist alike. The issue says "in the roster", but the inbound match also picks watchlist creators, and the AC requires that no rival creator lands in Tier 1.

## My calls (approved with the design)

**Synthetic brief (`ParsedBrief`):**
- `brand`, `category`: the opportunity's (the competitor's catalog spelling and category).
- `budget_eur`: `counter_budget(campaign.est_spend_eur)` (decision 2), computed in `services/pricing.py`.
- **Target:** the rival creators' audiences (verified first, else estimated, via `creator_audience`), weighted by each creator's views in the campaign. Creators with no audience data are skipped.
  - `target_age_bands`: the bands with a combined share ≥ 0.20, in `AgeBand` order.
  - `target_countries`: the countries with a share ≥ 0.10, `OTHER` dropped, highest share first.
  - With no audience data at all, both are empty (fit counts as unknown).
- `objectives`: `Reach the audience <rival> reached with <n> creators`, plus the decision-3 line when the angle is not empty.
- `mandatory_messages`, `exclusions`: empty. `timeline`, `max_under18_share`: null. The competitor's catalog age restriction still applies through `brief_under18_limit`.
- **Competitor chips:** the competitor's catalog `competitors` plus the rival, de-duplicated by `fold`, catalog order then the rival. A competitor outside the catalog gets `[rival]`. Because chips are sent, `expand_competitors` never calls the LLM.

**Forced blocks:**
- Each rival creator gets `Finding(severity="hard_block", reason="Ran <rival>'s paid campaign <first_seen> – <last_seen>: blocked for this counter-campaign", exposure=<that creator's newest exposure in the campaign>)`. Exposures are read through `EXPOSURE_SELECT` + `exposure_from_row`, inside the org.
- The audit step puts the finding first in that creator's audit and sets the severity to `hard_block`. `select_tier1` then sets the creator aside, and `assemble_offer` lists them in `excluded` with the evidence.
- A rival creator who is not indexed is never a candidate and is not listed. Same as any unindexed creator.

**Offer:** `source = "radar"`, `source_campaign_id` = the campaign's ID. This keeps the campaign through re-scans (`save_scan` hides it instead of deleting it). The offer opens through `GET /api/offers/{id}` like any other. Tier 2 is whatever the inbound run produces: empty until #18, and filled with Vault slots once #18 lands, with no #34 change.

**Endpoint:** a dependency loads the org's opportunity on a current campaign and returns 404 before the stream starts. The SSE events are the inbound graph's, with `build_synthetic_brief` first; `save_offer` `done` carries `result_id` = `offer_id`. Errors arrive as an `error` event, as in `/briefs/run`.

**AC-09:** `scripts/build_counter.py` times a build on the real database and checks the blocks; the duration goes in the issue. This needs at least one real opportunity, which depends on #33's real-data task (watchlist creators indexed).

## Non-goals

Concepts (#56), Tier 2 contents (#18), the radar UI and the Build button (#36), pitches (#35), changes to the contract mock or to `schemas.py`.

## Acceptance criteria → tasks

| AC (issue #34) | Task |
|---|---|
| Builds a `ParsedBrief` with brand = competitor, budget = spend rounded to a tier, target = combined audience, rival roster creators blocked | 1, 2, 3 |
| Runs the inbound graph, saves the offer with `source = radar`, streams SSE steps ending with `offer_id` | 4, 5 |
| No rival creator in Tier 1; each blocked with the campaign exposure as evidence | 3, 4, 5 |
| Offer opens through `GET /api/offers/{id}`, Tier 2 included | 5 |
| AC-09: < 60 s on a cached index, duration logged in the issue | 6 |
