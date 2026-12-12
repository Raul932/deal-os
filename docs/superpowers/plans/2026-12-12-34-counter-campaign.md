# One-click counter-campaign (issue #34) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). 

**Goal:** `POST /api/radar/opportunities/{id}/build` turns a radar opportunity into a synthetic brief for the competitor and runs the inbound graph on it. The run streams the inbound steps over SSE and saves a `source = radar` offer, with every creator of the rival's campaign hard-blocked by the campaign evidence. The last event carries `offer_id`.

**Architecture:** The inbound graph gets a swappable first step. The counter-campaign uses `build_synthetic_brief` (in `graphs/radar.py`) in place of `parse_brief`, and every later step is the inbound one, so the step names match the contract mock `events_radar_build.json`. The first step also hands the run its source, campaign ID and a set of forced hard-block findings, which the audit step merges into the ledger audit. The competitor list is the catalog's list plus the rival, so the build makes no LLM call.

**Tech Stack:** Python 3.11, FastAPI (`fastapi.sse`), Pydantic v2, LangGraph, SQLite, pytest.

**Spec:** `docs/superpowers/specs/2026-12-12-34-counter-campaign-design.md` (the text is in the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-34-counter-campaign.md` (Task 1 copies this plan there).
**Branch:** `be/34-counter-campaign`, branched from `be/33-radar-campaigns`: #33 has no PR yet. Once the pipeline merges #33, run `git rebase --onto origin/main be/33-radar-campaigns`.

---

## Design (saved as the spec in Task 1)

### Context

Market Radar (#33) finds rivals' paid creator campaigns and turns every competitor of the campaign brand into a scored opportunity. #34 is the "Build counter-campaign" button: one click gives the competitor an offer, sized like the rival's campaign and aimed at the same audience, without the creators the rival just used. Gate G4 / AC-09: a counter-campaign builds in under 60 s with the rival's creators blocked. The endpoint is a mock today (`backend/app/api/radar.py`, `mock_events("events_radar_build")`).

### Decisions (Raul, 2026-12-12)

1. **Approach:** reuse the inbound graph with a swappable first step (`build_synthetic_brief` in place of `parse_brief`). A separate counter graph that copied the inbound wiring was rejected: it would drift once #18 (Tier 2) and #56 (concepts) change the inbound run.
2. **Budget:** a euro ladder in `pricing.yaml`, `counter_budget_steps: [5000, 10000, 25000, 50000, 100000]` (placeholders, tuned in Phase 6). The budget is the smallest step ≥ the rival's estimated spend. Above the top step, it is the spend rounded up to the next multiple of the top step. A spend of 0 gives the first step.
3. **"Differentiate from" hint:** concepts don't exist yet (#56), so the rival's angle goes into the synthetic brief's `objectives` as `Differentiate from <rival>'s angle: <angle>`. It is saved with the offer, and #56 reads it from the brief. No shared-schema change.
4. **Blocking:** every creator of the rival's campaign is blocked, roster and watchlist alike. The issue says "in the roster", but the inbound match also picks watchlist creators, and the AC requires that no rival creator lands in Tier 1.

### My calls (approved with the design)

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

### Non-goals

Concepts (#56), Tier 2 contents (#18), the radar UI and the Build button (#36), pitches (#35), changes to the contract mock or to `schemas.py`.

### Acceptance criteria → tasks

| AC (issue #34) | Task |
|---|---|
| Builds a `ParsedBrief` with brand = competitor, budget = spend rounded to a tier, target = combined audience, rival roster creators blocked | 1, 2, 3 |
| Runs the inbound graph, saves the offer with `source = radar`, streams SSE steps ending with `offer_id` | 4, 5 |
| No rival creator in Tier 1; each blocked with the campaign exposure as evidence | 3, 4, 5 |
| Offer opens through `GET /api/offers/{id}`, Tier 2 included | 5 |
| AC-09: < 60 s on a cached index, duration logged in the issue | 6 |

---

## Global Constraints

- Python runs only through `uv run` from `backend/`. Checks: `ruff`, `pyright` (strict), `pytest`; run `pnpm check:be` (and `pnpm check` before the PR).
- No LLM arithmetic: the budget is computed in `backend/app/services/pricing.py`.
- `schemas.py`, `contracts/` and the mocks do not change (no shared-file edits, no `pnpm types` diff).
- Every query is scoped to the org of `X-Org-Id`.
- Commits are made by path; end each message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **An opportunity of another org, or on a hidden campaign (`is_current = 0`), or an unknown ID:** 404 before any event. The test goes in Task 5.
2. **A rival creator excluded earlier in the run** (for example over the competitor's under-18 limit): they must still appear once in `excluded`, as a hard block, not twice. The test goes in Task 4.
3. **A rival campaign with an empty angle:** objectives hold only the reach line, with no "Differentiate from" line ending in a colon. The test goes in Task 3.
4. **The rival is already on the competitor's catalog list, under another spelling:** the chips must not list it twice. The test goes in Task 3.
5. **The normal brief run is unchanged:** `/briefs/run` still starts with `parse_brief`, saves `source = "brief"` and has `source_campaign_id = None`. The existing tests in `test_briefs_run.py` and `test_inbound_graph.py` stay green, plus one assertion in Task 4.

---

### Task 1: Branch, spec, plan and the budget ladder

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-34-counter-campaign-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-34-counter-campaign.md` (this plan)
- Modify: `backend/config/pricing.yaml`, `backend/app/config.py` (`PricingConfig.counter_budget_steps: list[float]`), `backend/app/services/pricing.py`
- Test: `backend/tests/test_pricing.py`

**Interfaces:**
- Produces: `counter_budget(spend_eur: float, cfg: PricingConfig | None = None) -> float` in `services/pricing.py`.

- [ ] **Step 1:** `git switch be/33-radar-campaigns && git switch -c be/34-counter-campaign`. Save the spec and copy this plan into the two docs paths. Commit both by path: "Counter-campaign spec and plan (#34)".
- [ ] **Step 2: Write the failing tests** in `test_pricing.py`, with `cfg = load_pricing()` and steps `[5000, 10000, 25000, 50000, 100000]`:

```python
@pytest.mark.parametrize(("spend", "budget"), [
    (0, 5000), (4999.99, 5000), (5000, 5000), (5000.01, 10000),
    (18_340, 25000), (100_000, 100000), (100_000.01, 200000), (250_000, 300000),
])
def test_counter_budget_rounds_up_to_a_step(spend: float, budget: float) -> None:
    assert counter_budget(spend) == budget

def test_counter_budget_steps_come_from_config() -> None:
    cfg = load_pricing().model_copy(update={"counter_budget_steps": [1000.0, 3000.0]})
    assert counter_budget(2000, cfg) == 3000 and counter_budget(7000, cfg) == 9000
```

- [ ] **Step 3:** Run `uv run pytest tests/test_pricing.py -k counter_budget -v`. Expected: FAIL (ImportError).
- [ ] **Step 4:** Add `counter_budget_steps: [5000, 10000, 25000, 50000, 100000]` to `pricing.yaml`, with a comment line like its neighbours. Add the field to `PricingConfig`. Implement `counter_budget`: the smallest step ≥ spend; else `ceil(spend / top) * top`.
- [ ] **Step 5:** Run `uv run pytest tests/test_pricing.py tests/test_config.py -v`. Expected: PASS.
- [ ] **Step 6:** Commit: "Counter-campaign budget ladder (#34)".

### Task 2: Combined target audience

**Files:**
- Modify: `backend/app/services/audience.py`
- Test: `backend/tests/test_audience.py`

**Interfaces:**
- Produces: `combined_target(weighted: Sequence[tuple[Audience, int]]) -> tuple[list[AgeBand], list[str]]` and the constants `TARGET_AGE_MIN_SHARE = 0.20`, `TARGET_COUNTRY_MIN_SHARE = 0.10`. `weighted` holds pairs of (audience, campaign views). A weight of 0 counts as 1, so a creator with 0 views still counts.

- [ ] **Step 1: Write the failing tests:**
  - `test_combined_target_weights_by_views`: audience A (`18-24: 0.6, 25-34: 0.4`; `RO: 0.9, OTHER: 0.1`) with 300 000 views, and audience B (`13-17: 0.5, 35+: 0.5`; `MD: 1.0`) with 100 000 views. The result is `(["18-24", "25-34"], ["RO", "MD"])`: 13-17 and 35+ are 0.125 each, MD is 0.25 and OTHER is dropped.
  - `test_combined_target_empty`: `combined_target([]) == ([], [])`.
  - `test_combined_target_band_order_is_age_order`: the shares put 35+ above 18-24, and the result is still ordered `["18-24", "35+"]`.
- [ ] **Step 2:** Run `uv run pytest tests/test_audience.py -k combined_target -v`. Expected: FAIL.
- [ ] **Step 3:** Implement it: weighted average of `age_band_shares` and `country_shares`, divided by the total weight. Bands are ordered as in `AgeBand`; countries by share descending, then by code.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: "Combined target audience of a rival campaign (#34)".

### Task 3: The synthetic brief

**Files:**
- Modify: `backend/app/services/radar.py` (read helpers), `backend/app/graphs/radar.py` (`build_counter_brief`)
- Test: `backend/tests/test_radar_counter.py` (new; reuse `creator`, `paid`, `TODAY` from `tests/test_radar.py` and `seed_wolt_campaign`, `ANSWER` from `tests/test_radar_graph.py`, then `run_scan(org.id, TODAY, FakeClient([ANSWER]))` to get a real opportunity)

**Interfaces:**
- Consumes: `counter_budget` (Task 1), `combined_target` (Task 2).
- Produces:
  - `services/radar.py`: `get_opportunity(conn, org_id: int, opportunity_id: int) -> Opportunity | None`, which returns only an opportunity on a current campaign of the org (same query as `list_opportunities`, plus `o.id = ?`). Also `get_campaign_row(conn, org_id: int, campaign_id: int) -> sqlite3.Row | None`.
  - `graphs/radar.py`:
    ```python
    @dataclass(frozen=True)
    class CounterBrief:
        request: BriefRunRequest        # brief + competitor chips
        campaign_id: int
        rival: str                      # the campaign brand
        est_spend_eur: float
        blocked: dict[int, Finding]     # creator id -> forced hard_block finding
    def build_counter_brief(conn, org_id: int, opportunity_id: int, media_base: str,
                            cfg: PricingConfig | None = None) -> CounterBrief
    ```
    It raises `LookupError` when `get_opportunity` returns None. The values follow the "Synthetic brief" and "Forced blocks" sections of the design.

- [ ] **Step 1: Write the failing tests**, on the seeded Wolt campaign (Ana, Bogdan; competitors Glovo, Bolt Food) and the Glovo opportunity:
  - `test_brief_is_for_the_competitor`: `brief.brand == "Glovo"`, `brief.category == "food_delivery"`, `brief.budget_eur == counter_budget(campaign.est_spend_eur)`.
  - `test_brief_target_is_the_rivals_combined_audience`: give Ana and Bogdan `estimated_audience_json`. The result equals `combined_target` of those audiences weighted by their campaign views.
  - `test_brief_objectives_carry_the_rival_angle`: the objectives equal `["Reach the audience Wolt reached with 2 creators", "Differentiate from Wolt's angle: Late-night food"]`.
  - `test_empty_angle_gives_no_differentiate_line` (Review Focus 3).
  - `test_chips_are_catalog_competitors_plus_rival`: Glovo's catalog lists `["Wolt SRL", "Tazz"]`, with "Wolt SRL" a name variant of Wolt. The chips equal `["Wolt SRL", "Tazz"]`: the rival is not added twice (Review Focus 4). Glovo with no catalog competitors gives `["Wolt"]`.
  - `test_every_rival_creator_is_blocked_with_evidence`: Bogdan is `is_roster = 0`. `blocked` has the keys `{ana, bogdan}`, each `hard_block`, and each exposure id is that creator's newest campaign exposure.
  - `test_unknown_or_foreign_opportunity_raises`: a missing ID, or an opportunity of another org, raises `LookupError`.
- [ ] **Step 2:** Run `uv run pytest tests/test_radar_counter.py -v`. Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement the two read helpers and `build_counter_brief`. Creators and their views come from the campaign's `creators_json`. Audiences come from one `SELECT id, verified_audience_json, estimated_audience_json FROM creators WHERE org_id = ? AND id IN (…)` + `creator_audience`. The competitor's catalog row comes from `find_sponsor`. Fold-dedup is `services.orgs.fold`, checked against the rival's name and its `name_variants`.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: "Radar: synthetic brief for a counter-campaign (#34)".

### Task 4: Inbound graph: swappable first step, forced blocks, offer source

**Files:**
- Modify: `backend/app/graphs/inbound.py`
- Test: `backend/tests/test_inbound_graph.py`, `backend/tests/test_inbound.py`

**Interfaces:**
- Produces:
  - `InboundState` gains `source: OfferSource`, `source_campaign_id: int | None` and `blocked: dict[int, Finding]`. `run_inbound` sets them to `"brief"`, `None` and `{}`.
  - `FirstStep = tuple[str, Callable[[InboundState], Update], Callable[[InboundState, Update], str]]`, and `build_inbound_graph(first: FirstStep | None = None)`. None means `("parse_brief", _parse_node, _parse_detail)`. The first node's name replaces `parse_brief` in the edges; every other step is unchanged.
  - `force_blocks(audits: dict[int, CreatorAudit], blocked: Mapping[int, Finding]) -> dict[int, CreatorAudit]`: for each blocked id present in `audits`, the finding goes first and the severity becomes `hard_block`. Ids not in `audits` are ignored. `_audit_node` applies it with `state["blocked"]`.
  - `assemble_offer(..., source: OfferSource = "brief", source_campaign_id: int | None = None)`. `_assemble_node` passes them from the state.

- [ ] **Step 1: Write the failing tests:**
  - `test_force_blocks_puts_the_finding_first_and_blocks`: a clean audit with one soft warning becomes `hard_block`, with `findings[0]` the forced finding. An id missing from `audits` is not added.
  - `test_forced_block_leaves_tier1`: run `select_tier1` on the result. The creator is in `blocked`, not in `picked`.
  - `test_assemble_offer_carries_source`: `assemble_offer(..., source="radar", source_campaign_id=7)` gives `offer.source == "radar"` and `offer.source_campaign_id == 7`.
  - `test_audience_excluded_rival_listed_once` (Review Focus 2): a forced-blocked creator who is also over the under-18 limit appears exactly once in `offer.excluded`, as `hard_block`, and their findings include the forced one.
  - `test_custom_first_step_replaces_parse_brief`: `build_inbound_graph(("build_synthetic_brief", …))` has the node `build_synthetic_brief` and no `parse_brief`.
  - In `test_briefs_run.py::test_run_endpoint_streams_and_saves`, also assert `offer.source == "brief"` and `offer.source_campaign_id is None` (Review Focus 5).
- [ ] **Step 2:** Run `uv run pytest tests/test_inbound_graph.py tests/test_inbound.py tests/test_briefs_run.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement the interfaces above. `STEPS` stays the brief run's tuple. Add `COUNTER_STEPS` in `graphs/radar.py` in Task 5, not here.
- [ ] **Step 4:** Run the same command. Expected: PASS, including every existing test.
- [ ] **Step 5:** Commit: "Inbound graph: swappable first step, forced blocks, offer source (#34)".

### Task 5: The counter-campaign run and endpoint

**Files:**
- Modify: `backend/app/graphs/radar.py`, `backend/app/api/radar.py`
- Test: `backend/tests/test_radar_counter.py`, `backend/tests/test_radar_api.py`

**Interfaces:**
- Consumes: `build_counter_brief` (Task 3), `build_inbound_graph(first=…)` and the new state keys (Task 4), `stream_events` (`graphs/events.py`).
- Produces:
  - In `graphs/radar.py`: `COUNTER_STEPS = ("build_synthetic_brief", *inbound.STEPS[1:])`.
  - The node `_counter_brief_node(state) -> Update` returns `brief` (through `inbound.check_brief`), `request`, `source="radar"`, `source_campaign_id` and `blocked`. Its detail reads like `Glovo vs Wolt · budget €25,000.00 (rival spend est. €18,340.00) · 2 rival creators blocked`, with the euro format of `inbound._eur`.
  - `run_counter_campaign(org_id: int, opportunity_id: int, today: date, media_base: str, llm: ModelClient) -> AsyncIterator[RunEvent]`.
  - `api/radar.py`: the dependency `current_opportunity(opportunity_id: int, org: CurrentOrg, conn: Db) -> Opportunity` raises 404 when `get_opportunity` is None. The route `build_counter_campaign(opportunity: Annotated[Opportunity, Depends(current_opportunity)], org, request, llm: fast_llm)` yields the run's events. Remove the `mock_events` import if it becomes unused (keep `mock_list` for cooldowns).

- [ ] **Step 1: Write the failing tests** in `test_radar_api.py`, using `read_events` from `tests/test_sse.py` and the `fixed_today` fixture already there:
  - `test_build_streams_and_saves_a_radar_offer`: seed the Wolt campaign plus a third indexed roster creator, Cara, with no Wolt post. Scan, then POST build on the Glovo opportunity. Check:
    - the event steps in order equal `COUNTER_STEPS`, each `running` then `done`;
    - the last event is `save_offer`/`done` with an int `result_id`;
    - `GET /api/offers/{result_id}` returns 200 with `source == "radar"`, `source_campaign_id` = the campaign's ID and `brand == "Glovo"`;
    - Ana and Bogdan are absent from `tier1.creators` and present in `excluded` with `severity == "hard_block"`, and `findings[0].exposure` is not None;
    - Cara is in Tier 1;
    - `tier2` is a valid `OfferTier`.
  - `test_build_step_names_match_the_contract_mock`: `COUNTER_STEPS` equals the ordered distinct `step` values of `contracts/mocks/events_radar_build.json`.
  - `test_build_unknown_opportunity_is_404`, `test_build_other_orgs_opportunity_is_404`, `test_build_hidden_campaign_is_404` (Review Focus 1). The last one sets `campaigns.is_current = 0` directly.
  - Add `("post", "/api/radar/opportunities/1/build")` to the parametrized `test_radar_routes_require_org_header`, if it isn't already there.
- [ ] **Step 2:** Run `uv run pytest tests/test_radar_api.py tests/test_radar_counter.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the interfaces above. `run_counter_campaign` builds a state like `run_inbound`'s, with `opportunity_id` in it for the first node. The first node opens its own connection, like the inbound nodes.
- [ ] **Step 4:** Run the same command. Expected: PASS. Then run `pnpm check:be`. Expected: green, and `git status` shows no change under `contracts/` or `frontend/`.
- [ ] **Step 5:** Commit: "Radar: build a counter-campaign over SSE (#34)".

### Task 6: AC-09 on real data, then the PR

**Files:**
- Create: `backend/scripts/build_counter.py`
- Test: `backend/tests/test_build_counter_cli.py` (a smoke test on the test database, following the pattern of `tests/test_cluster_campaigns_cli.py`)

**Interfaces:**
- Consumes: the endpoint (Task 5) through `TestClient(app)`, `sse_events` and `recompute` from `scripts/run_brief.py`.
- Produces: `uv run python -m scripts.build_counter [--org SLUG] [--opportunity ID]`. With no ID, it uses the top opportunity of `GET /radar/opportunities`. It prints:
  - each event;
  - the wall-clock duration in seconds;
  - the offer ID;
  - `blocked: OK`, if every campaign creator is absent from Tier 1 and is a `hard_block` in `excluded` with evidence (or is not indexed), else the first failure;
  - `prices: <recompute result>`.

  The exit code is 1 on any failure or when the duration is ≥ 60 s.

- [ ] **Step 1:** Write the smoke test: seed the Wolt campaign in the test DB, scan with the fake LLM, run the script's `main([...])`, and assert the output has `blocked: OK` and exit 0.
- [ ] **Step 2:** Run `uv run pytest tests/test_build_counter_cli.py -v`. Expected: FAIL. Implement the script. Run it again. Expected: PASS.
- [ ] **Step 3:** Commit: "Radar: build_counter script for AC-09 (#34)".
- [ ] **Step 4: Real data.** Check that the demo org has at least one opportunity (`GET /api/radar/opportunities` after a real scan). If it has none, stop and tell Raul: this waits on #33's watchlist data. Otherwise run `uv run python -m scripts.build_counter` twice; the second run is on a warm cache. Write both durations, the opportunity, the blocked creators and the offer ID in issue #34 (`gh issue comment 34`). Then tick the AC that passed with `gh issue edit`.
- [ ] **Step 5:** Run `pnpm check`. Expected: green. Push, then `gh pr create`: the body has "Closes #34", the ticked ACs, the AC-09 timing, a note that the branch is stacked on #33, and ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. Run `gh pr checks --watch` until it's green, then stop. Do not merge.

---

## Verification (end to end)

1. `pnpm check` is green; there's no diff in `contracts/openapi.json` or `frontend/lib/types.ts`.
2. `uv run pytest tests/test_radar_api.py -k build -v` shows the SSE steps match the mock, the offer has `source=radar`, the rival creators are hard-blocked with evidence, and 404s are returned for foreign, hidden and unknown opportunities.
3. `uv run python -m scripts.build_counter` on the real demo org prints `blocked: OK` and `prices: OK`, with a duration under 60 s; the result is logged in issue #34.
4. `pnpm dev`, then `curl -N -X POST -H "X-Org-Id: <id>" localhost:8000/api/radar/opportunities/<id>/build` streams the steps. `GET /api/offers/<offer_id>` opens the offer.
