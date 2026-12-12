# Inbound run endpoint and the offer (issue #11) — design

Plan: `docs/superpowers/plans/2026-12-12-11-run-endpoint-offer.md`

## Context

Issue #11 (S2, H5–H6) is the last backend step of Slice 2 and feeds Gate S2: a pasted brief runs end to end on real data, one demo creator is hard-blocked with clickable evidence, and the client totals equal the backend totals to the cent.

What's true today (found while planning):
- #9 is PR #66 (open, CI green). #10 is on `be/10-severity-match-tier1` (`D:\Hackstage\deal-os-10`), with Tasks 2–5 committed (up to `2acf54d`) and its PR still to open. #11 uses #10's `AskingBrand`, `asking_brand`, `audit_exposures`, `CreatorAudit`, `match_creators`, `MatchResult`, `Candidate`, `ExcludedCreator`, `select_tier1`, `Tier1Pick` and `PricedCandidate` (see the #10 plan, Tasks 2–4), and #9's `pricing.py` (`creator_cpm`, `creator_price`, `offer_total`).
- The contract already fits, so **no shared file changes**. `Offer`, `OfferTier`, `OfferCreator` (with `included`, `median_views_10`, `cpm_eur`, `price_eur`), `Finding`, `RunEvent(step, status, detail, result_id)` and `RunStatus = running | done | error` all exist in `schemas.py`. The `offers` table exists in `models/db.py`.
- The offer fixture (`contracts/mocks/offer.json`) puts the hard-blocked creator in `offer.excluded`, with `included: false` and the evidence in `findings`. The frontend's `lib/sse.ts` treats the first event with a `result_id` as success and a `status: "error"` event as failure.
- `BriefRunRequest` carries a brief that is **already parsed** (the user edits it after `POST /api/briefs/parse`), plus optional competitor chips.
- LangGraph is **not** in `backend/pyproject.toml`. Raul chose to add it now.
- `creators.EXPOSURE_SELECT` and `exposure_from_row` already exist (from the #63 review fix).
- Tests that assert the stubs: `test_contract.py` (`GET /api/offers/1` in `JSON_CASES`) and `test_sse.py` (the brief run in `SSE_CASES`).
- Real data: Brief 3 (Pepsi, €40,000, exclusions `competitor_deals` and `alcohol`) parses through the Gemini cache. Selly's Coca-Cola `paid_ad` on 2026-12-08 (`https://www.tiktok.com/@selly/video/7716977966730759446`) is the Hard Block. For Brief 2 (Glovo), Theo Zeciu's Wolt post (2026-12-09) does the same.

---

## Design

**Intent.** Gate S2 is the first time the Deal Room's promise is visible end to end: paste a brief and get a priced offer that leaves out the creator who just did a paid post for a competitor, with the proof one click away. The numbers must survive the frontend recomputing them.

**Goals:** the six acceptance criteria of #11. **Non-goals:** `query_vault` and Tier 2 (#18), `generate_concepts` (#56), audience (#17), PDF briefs, an LLM fallback for unknown brands (#51), Radar-sourced offers (#34). **Anti-goals:**
- a run that never ends
- a total that differs from the sum of the included prices
- a blocked creator counted in the total
- another organization's offer or creators visible
- an offer saved after a failed step
- a mock event or a mock offer presented as live

**Approaches.**
- **Chosen (Raul): LangGraph now.** A `StateGraph` with match and audit as parallel branches, streamed with `astream(stream_mode="custom")`. It matches the declared stack and the plan's diagram, and later graphs (production, radar) reuse the same wrapper.
- **Rejected: a plain ordered step runner.** No dependency and no thread questions, but it departs from the stack, and the parallel steps in P5 (`generate_concepts`) would need it rewritten.

**Decisions** (Raul's where marked, otherwise my calls)

1. **LangGraph (Raul).** `uv add langgraph` in `backend/`. The graph is `parse_brief → expand_competitors → {match_creators, audit_exposures} → select_tiers → compute_pricing → assemble_offer → save_offer`, with no checkpointer. The state is a `TypedDict`, and the two parallel nodes write different keys, so no reducers are needed.
2. **One SQLite connection per node.** LangGraph runs sync nodes in worker threads, and the parallel branches would otherwise share one connection across threads. Each node opens `connect()` and closes it (`contextlib.closing`). `connect()` reads `DATA_DIR`, so tests reach the temp database.
3. **Events.** Every step sends `running` when it starts and `done` when it ends, with a human `detail` (for example `"7 candidates · 1 excluded by the brief · 20 not indexed"`), as the fixture does. This reads "one SSE event per graph step" as one running/done pair per step. The `save_offer` `done` event carries `result_id = offer_id`. The match and audit events may interleave. Only these 8 steps stream: the fixture's `query_vault` and `generate_concepts` arrive with #18 and #56.
4. **Errors never hang.** The `step()` wrapper catches any exception in a node, sends `{step, "error", detail}` and raises `StepFailed`. `run_inbound` ends the stream on `StepFailed`. Any other exception becomes an error event with `step = "run"`. The whole run sits inside `asyncio.timeout(RUN_TIMEOUT_S = 60)`, and a timeout gives an error event `"The run took longer than 60 s"`. Nothing is saved unless `save_offer` itself succeeds.
5. **The `parse_brief` step checks; it does not parse.** The run receives an already-parsed `ParsedBrief`, so this step makes no LLM call:
   - it needs `brand` (`"The brief needs a brand"`) and `budget_eur` (`"The brief needs a budget in euros"`)
   - it re-applies the catalog spelling and category with `find_sponsor`
   - it upper-cases the countries
6. **Audit everyone indexed.** `audit_exposures` runs in parallel with match, so it cannot wait for the candidate list. It audits every indexed creator of the organization (`median_views_10 IS NOT NULL`): one id query, then #10's single exposure query. Creators excluded by the brief are audited too.
7. **Where each creator lands** (it follows the fixture):
   - `tier1.creators`: picked (`included: true`) and over-budget (`included: false`, so the UI toggle can add them back), in rank order
   - `excluded`: hard-blocked creators, then creators hit by an exclusion, with `included: false`. An exclusion hit gets the severity `hard_block` and a first finding: `"The brief excludes '{tag}': {brand} ({category}) post {age} days ago"`, carrying that exposure.
   - `tier2`: empty (`creators: [], slots: [], internal_assets: [], total_eur: 0`) until #18
   - Not-indexed creators are left out (they cannot be priced) and counted in `match_creators`' detail.
   - `avatar_url` and `entity_name` come from the creators and entities tables. `audience: null` and `concepts: []`.
8. **Pricing.** `select_tiers` is #10's greedy `select_tier1`, which prices while it fits the budget. `compute_pricing` prices the creators excluded by the brief with the same `creator_cpm` and `creator_price`. It sets `tier1.total_eur = offer_total(prices of included creators)`, so the total always equals the sum of the included prices to the cent. Every euro figure comes from `pricing.py`.
9. **The offer row.**
   - `source = "brief"`, `org_id` set
   - `category` is the brief's category, else the expansion's, else `"uncategorized"`
   - `competitors` holds the chips if sent, else the catalog's
   - `share_token = secrets.token_urlsafe(16)` and `total_eur = tier1.total_eur`
   - `created_at` in UTC ISO
   - tiers, `excluded` and the parsed brief are stored as JSON
   `GET /api/offers/{id}` reads `WHERE id = ? AND org_id = ?`, and any miss is a 404.
10. **Today and the media base**: the same values the creators API uses (its `today` and `media_base` from the request), passed in from the endpoint.

