# Inbound run endpoint and the offer (issue #11) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules: no agent code reviews (skip any "final review" step); never merge (open the PR, get CI green, stop). Raul says when and which tasks run.

**Goal:** `POST /api/briefs/run` runs the inbound LangGraph on an edited brief, streams each step over SSE and saves a Tier 1 offer. `GET /api/offers/{id}` returns that offer with its raw pricing inputs, scoped to the organization.

**Architecture:** A LangGraph `StateGraph` in `graphs/inbound.py` wraps #9's and #10's plain functions as nodes. `match_creators` and `audit_exposures` run as parallel branches. A shared `step()` wrapper (`graphs/events.py`) emits `running`, `done` and `error` `RunEvent`s through LangGraph's custom stream. A new `services/offers.py` saves the offer to the existing `offers` table and reads it back.

**Tech Stack:** Python 3.11, `uv`, FastAPI 0.168 (`fastapi.sse.EventSourceResponse`), LangGraph (new dependency), SQLite, Pydantic v2, pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-11-run-endpoint-offer-design.md` (written in Task 1 from the Context and Design sections below)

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

## Design (→ spec file)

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

---

## Global Constraints

- Python only through `uv run` from `backend/`. `ruff`, `pyright` strict and `pytest` stay green. `pnpm check` is green before the PR.
- No shared file changes (`schemas.py`, `contracts/`, `.env.example`, root `package.json`). If one turns out to be needed, stop and ask Raul to tell Marcu first.
- Every euro figure comes from `services/pricing.py`.
- Every read is scoped by `org_id`. Tests never touch the network or the real `data/`.
- The backend lockfile changes only through `uv add langgraph` (backend is Raul's lane).
- Never force-push. If #10 is still unmerged, branch from `be/10-severity-match-tier1`. Once #10 merges, run `git rebase --onto origin/main be/10-severity-match-tier1` before the first push.

## Review Focus

1. **A failure in a parallel branch** (match or audit raises): an error event for that step, the stream closes, no row in `offers`, no `save_offer` event. Test in Task 4.
2. **A brief with no brand or no budget**: an error event on `parse_brief`, no later step runs, nothing saved. Test in Task 4.
3. **Totals to the cent** with prices that do not add exactly in binary (for example €0.10 + €0.20): `tier1.total_eur == offer_total(included prices)`, and each `creator_price(median_views_10, cpm_eur) == price_eur`. Test in Task 3.
4. **Two organizations**: org B's creators never appear in org A's offer, and org B's header on org A's offer gets a 404. Test in Task 5.
5. **A stuck node**: with `RUN_TIMEOUT_S` patched to 0.2 s and a node that sleeps, the stream ends with an error event and does not hang. Test in Task 4.

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/graphs/events.py` (new) | `StepFailed`, `step(name, fn)` wrapper that emits `RunEvent`s through `get_stream_writer()`, `stream_events(graph, state, timeout_s)` |
| `backend/app/graphs/inbound.py` | + `InboundState`, `check_brief`, `price_excluded`, `assemble_offer`, the node functions, `build_inbound_graph()`, `run_inbound(...)` |
| `backend/app/services/offers.py` (new) | `save_offer`, `get_offer` |
| `backend/app/api/briefs.py`, `backend/app/api/offers.py` | Real `POST /briefs/run` and `GET /offers/{id}` |
| `backend/scripts/run_brief.py` (new), `backend/scripts/briefs/brief2_glovo.txt`, `brief3_pepsi.txt` (new) | Real-data run through the app in-process |
| `backend/pyproject.toml`, `backend/uv.lock` | + `langgraph` |
| Tests | `test_offers.py`, `test_inbound_graph.py`, `test_briefs_run.py` (new); `test_contract.py`, `test_sse.py` (stub cases move out) |

---

### Task 1: Worktree, branch and docs

- [ ] **Step 1:** Create the worktree `D:\Hackstage\deal-os-11` on the new branch `be/11-run-endpoint-offer` from `be/10-severity-match-tier1` (`git worktree add ../deal-os-11 -b be/11-run-endpoint-offer be/10-severity-match-tier1`, run from `D:\Hackstage\deal-os`). This gives one agent per tree, because #10 is being built in `deal-os-10`.
- [ ] **Step 2:** Write the spec `docs/superpowers/specs/2026-12-12-11-run-endpoint-offer-design.md` (the Context and Design sections) and this plan as `docs/superpowers/plans/2026-12-12-11-run-endpoint-offer.md`. Commit both by path: `Plan issue #11: run endpoint and the offer`.
- [ ] **Step 3 (before Task 2 starts):** #10's Tasks 2–4 must be committed. Rebase this local, unpushed branch onto them with `git rebase be/10-severity-match-tier1`, or onto `origin/main` per Global Constraints if #10 has merged. Run `uv run pytest -q`: it should PASS.

### Task 2: The offer store and `GET /api/offers/{id}` (AC 2, AC 5)

**Files:** Create `backend/app/services/offers.py`, `backend/tests/test_offers.py`. Modify `backend/app/api/offers.py`, `backend/tests/test_contract.py`.

**Interfaces — Produces:**
```python
def save_offer(conn: sqlite3.Connection, org_id: int, offer: Offer) -> Offer
    # ignores offer.id and offer.share_token; returns the offer with the new id and token; commits
def get_offer(conn: sqlite3.Connection, org_id: int, offer_id: int) -> Offer | None
```

- [ ] **Step 1: Failing tests** in `test_offers.py`. A helper `sample_offer()` builds an `Offer` with id 0: one included and one over-budget creator in Tier 1, one hard-blocked creator in `excluded` with a `Finding` carrying an `Exposure`, and an empty Tier 2.
  - `test_save_then_get_round_trips`: `get_offer(conn, org.id, saved.id) == saved`, `saved.id > 0`, `len(saved.share_token) >= 16`, and the row has `source = 'brief'` and `total_eur == saved.tier1.total_eur`.
  - `test_get_is_org_scoped`: org B asking for org A's id gets `None`.
  - `test_offer_api_returns_saved_offer`: `GET /api/offers/{id}` with org A's headers returns 200, `Offer.model_validate(json) == saved`, and the raw inputs `median_views_10` and `cpm_eur` are present on every creator.
  - `test_offer_api_404s`: with `X-Org-Id` of org B → 404. An unknown id → 404.
- [ ] **Step 2:** `uv run pytest tests/test_offers.py -q`. Expected: FAIL on import.
- [ ] **Step 3:** Implement Decision 9. The route becomes `get_offer(offer_id: int, org: CurrentOrg, conn: Db) -> Offer`, with a 404 `"Unknown offer: {id}"`. Move the `GET /api/offers/1` case from `JSON_CASES` to `REAL_CASES` in `test_contract.py`, expecting 404 on the empty test database, with a comment pointing at `test_offers.py`.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS, 0 errors.
- [ ] **Step 5:** Commit: `Save offers and serve GET /api/offers/{id} per organization (#11)`.

### Task 3: The nodes beyond #10: check, price, assemble (AC 2, AC 3)

**Files:** Modify `backend/app/graphs/inbound.py`. Create `backend/tests/test_inbound_graph.py`.

**Interfaces:**
- Consumes: #10's `MatchResult`, `ExcludedCreator`, `CreatorAudit`, `Tier1Pick`, `PricedCandidate` and `asking_brand`; `creator_cpm`, `creator_price` and `offer_total` (`pricing.py`); `EXPOSURE_SELECT` and `exposure_from_row` (`creators.py`); `find_sponsor` (`orgs.py`).
- Produces:
  ```python
  def check_brief(conn: sqlite3.Connection, org_id: int, brief: ParsedBrief) -> ParsedBrief
      # Decision 5; raises ValueError with the exact messages there
  @dataclass(frozen=True)
  class PricedExclusion:
      excluded: ExcludedCreator
      exposure: Exposure
      median_views_10: int
      cpm_eur: float
      price_eur: float
  def price_excluded(conn: sqlite3.Connection, org_id: int, excluded: Sequence[ExcludedCreator],
                     media_base: str, cfg: PricingConfig | None = None) -> list[PricedExclusion]
      # one exposure query (EXPOSURE_SELECT ... WHERE c.org_id = ? AND b.id IN (...)) + one creators query
  def assemble_offer(conn: sqlite3.Connection, org_id: int, brief: ParsedBrief,
                     expansion: CompetitorExpansion | None, asking: AskingBrand, tier1: Tier1Pick,
                     audits: Mapping[int, CreatorAudit], exclusions: Sequence[PricedExclusion],
                     today: date, now: datetime) -> Offer      # id 0, share_token ""; Decisions 7–9
  ```
- [ ] **Step 1: Failing tests.** Use `add_creator` and an `UPDATE` for `median_views_10`, `default_cpm_eur` and `comments_to_views`, the same way #10's tests do.
  - `test_check_brief_requires_brand_and_budget`: `brand=None` → `ValueError("The brief needs a brand")`. `budget_eur=None` → `ValueError("The brief needs a budget in euros")`.
  - `test_check_brief_takes_catalog_spelling`: `"pepsi"` with a Pepsi sponsor → `"Pepsi"` and its category. `["ro"]` → `["RO"]`.
  - `test_assemble_places_every_creator`: from a `Tier1Pick` with picked, over-budget and blocked creators, plus one exclusion:
    - `tier1.creators` holds picked (`included`) then over-budget (not `included`), in rank order
    - `excluded` holds the blocked creator then the exclusion hit, all with `included: false`
    - the exclusion hit's first finding has `severity == "hard_block"` and its reason starts with `"The brief excludes 'alcohol'"`
    - `tier2 == OfferTier(creators=[], slots=[], internal_assets=[], total_eur=0)`
  - `test_totals_recompute_to_the_cent`: three picked creators priced €0.10, €0.20 and €1,234.565 (set through `median_views_10` and `default_cpm_eur`). For every Tier 1 creator, `creator_price(c.median_views_10, c.cpm_eur) == c.price_eur`, and `tier1.total_eur == offer_total(p for included)`. An over-budget creator's price is not in the total.
  - `test_offer_category_fallback`: no brief category and no expansion → `"uncategorized"`. The chips override the catalog competitors.
- [ ] **Step 2:** `uv run pytest tests/test_inbound_graph.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [ ] **Step 5:** Commit: `Add check_brief, price_excluded and assemble_offer (#11)`.

### Task 4: The LangGraph graph and its event stream (AC 1, AC 6)

**Files:** `uv add langgraph` (`pyproject.toml`, `uv.lock`). Create `backend/app/graphs/events.py`. Modify `backend/app/graphs/inbound.py` and `backend/tests/test_inbound_graph.py`.

**Interfaces — Produces:**
```python
# events.py
RUN_TIMEOUT_S: float = 60
class StepFailed(Exception): ...
def step(name: str, fn: Callable[[S], dict[str, Any]], detail: Callable[[dict[str, Any]], str],
         result_id: Callable[[dict[str, Any]], int | None] | None = None) -> Callable[[S], dict[str, Any]]
    # writes RunEvent(running) → runs fn → RunEvent(done, detail(update), result_id) ; on exception RunEvent(error, str(e)) and raise StepFailed
async def stream_events(graph: CompiledStateGraph, state: Mapping[str, Any]) -> AsyncIterator[RunEvent]
    # astream(stream_mode="custom") inside asyncio.timeout(RUN_TIMEOUT_S); Decision 4
# inbound.py
STEPS = ("parse_brief", "expand_competitors", "match_creators", "audit_exposures",
         "select_tiers", "compute_pricing", "assemble_offer", "save_offer")
class InboundState(TypedDict, total=False): ...   # org_id, request, today, media_base, brief, expansion,
                                                   # asking, match, audits, tier1, exclusions, offer, offer_id
def build_inbound_graph() -> CompiledStateGraph
def run_inbound(org_id: int, request: BriefRunRequest, today: date,
                media_base: str) -> AsyncIterator[RunEvent]
```
Each node opens its own connection (Decision 2). Emit events with `langgraph.config.get_stream_writer()`. If it does not reach sync nodes in the installed version, take the injected `writer: StreamWriter` node parameter instead. The Step 1 test shows which one works.

- [ ] **Step 1: Failing tests** (all async through `asyncio.run` or `anyio`, on the `conn` database; the seed is a Pepsi sponsor with Coca-Cola as competitor, a Selly-like creator with a Coca-Cola `paid_ad` 4 days old, and two clean creators):
  - `test_run_streams_every_step_and_ends_with_the_offer`: collect the events. Every step in `STEPS` has one `running` and one `done` event with a non-empty `detail`, `running` comes before `done` for each step, and the last event is `save_offer` with status `done` and `result_id` the id of the saved row. `match_creators` and `audit_exposures` both finish before `select_tiers` starts.
  - `test_failing_parallel_step_ends_the_stream`: monkeypatch #10's `audit_exposures` to raise `RuntimeError("boom")` → the last event is `{step: "audit_exposures", status: "error", detail: "boom"}`, no `save_offer` event, `SELECT COUNT(*) FROM offers` is 0.
  - `test_brief_without_brand_fails_at_parse_brief`: the only events are `parse_brief` running and error, with detail `"The brief needs a brand"`.
  - `test_stuck_step_times_out`: patch `RUN_TIMEOUT_S = 0.2` and make `match_creators` sleep 1 s → the stream ends within 2 s with a final `error` event whose detail contains `"longer than"`.
- [ ] **Step 2:** `uv run pytest tests/test_inbound_graph.py -q`. Expected: FAIL.
- [ ] **Step 3:** `uv add langgraph`, then implement. Edges: `START → parse_brief → expand_competitors`; `expand_competitors → match_creators` and `→ audit_exposures`; `[match_creators, audit_exposures] → select_tiers` (a join, one edge from the list); then a chain to `save_offer → END`. `save_offer` calls `services.offers.save_offer` and returns `offer_id`.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [ ] **Step 5:** Commit: `Wire the inbound LangGraph: parallel match and audit, streamed steps, errors and timeout (#11)`.

### Task 5: `POST /api/briefs/run` (AC 1, AC 5, AC 6)

**Files:** Modify `backend/app/api/briefs.py` and `backend/tests/test_sse.py`. Create `backend/tests/test_briefs_run.py`.

**Interfaces — Consumes:** `run_inbound` (Task 4), `CurrentOrg`, and the creators API's `today` and `media_base` helpers (Decision 10).

- [ ] **Step 1: Failing tests** in `test_briefs_run.py`, reusing `read_events` from `test_sse.py`. The seed is the same as Task 4, in org A, plus org B with its own indexed creator.
  - `test_run_endpoint_streams_and_saves`: `POST /api/briefs/run` (org A) gives `text/event-stream`, the 16 events of the 8 steps, and a last `result_id`. `GET /api/offers/{result_id}` returns the offer. The Selly-like creator is in `excluded`, with `severity == "hard_block"` and `findings[0].exposure.evidence_url` set, and is not in `tier1.creators`. `tier1.total_eur <= budget_eur`. Org B's creator appears nowhere.
  - `test_run_with_chips_overrides_competitors`: `competitors: ["Wolt"]` → the offer's `competitors == ["Wolt"]`, and the Selly-like creator is no longer blocked.
  - `test_offer_from_other_org_is_404`: org B's header on org A's `result_id` → 404.
  - `test_run_with_no_indexed_creators`: a fresh org → the run ends `done`, and the offer has an empty Tier 1 with `total_eur == 0`.
  Remove the brief-run case from `SSE_CASES` in `test_sse.py`. The org-header checks for this route move into `test_briefs_run.py` (400 without the header, 404 with an unknown org).
- [ ] **Step 2:** `uv run pytest tests/test_briefs_run.py -q`. Expected: FAIL (it still streams the mock).
- [ ] **Step 3:** Implement `run_brief(body: BriefRunRequest, org: CurrentOrg, request: Request) -> AsyncIterator[RunEvent]`, which delegates to `run_inbound`. Drop the `mock_events` import if it becomes unused.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS. `pnpm types` from the root gives no diff, because no response model changed.
- [ ] **Step 5:** Commit: `Serve POST /api/briefs/run from the inbound graph (#11)`.

### Task 6: Real data: the demo-story brief (AC 4, plus AC 1–3 on real data)

**Files:** Create `backend/scripts/run_brief.py`, `backend/scripts/briefs/brief3_pepsi.txt`, `backend/scripts/briefs/brief2_glovo.txt`.

`uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt [--org SLUG]` drives the real app in-process with `TestClient(app)` on the real database (the `scripts/detect.py` style: argparse, utf-8 stdout, `load_env`, the demo org slug by default). It runs `POST /api/briefs/parse` (cached Gemini), then `POST /api/briefs/run`, then `GET /api/offers/{id}`, and prints:
- each event (`step`, `status`, `detail`)
- Tier 1 (name, score, median views, CPM, price, included) and the total against the budget
- `excluded` (name, severity, first reason and its `evidence_url`)
- `recompute: OK`, or the first mismatch (each price through `creator_price`, the total through `offer_total`)

The brief files hold Brief 3's and Brief 2's text **exactly** as in `docs/plan/prep-pack.md`, so the parse hits the cache that #9 recorded.

- [ ] **Step 1:** Run the Pepsi brief. Expected:
  - all 8 steps `done` and an offer id
  - **Selly in `excluded`, `hard_block`**, with `"Paid Coca-Cola post N days ago, inside the 60-day cooldown" | https://www.tiktok.com/@selly/video/7716977966730759446`
  - Selly not in Tier 1, a total ≤ €40,000, and `recompute: OK`
  Fix whatever breaks: each fix gets a test in the task that owns the code.
- [ ] **Step 2:** Run the Glovo brief. Expected: **Theo Zeciu in `excluded`, `hard_block`** on the Wolt post, and a total ≤ €60,000.
- [ ] **Step 3:** Start the backend (`pnpm dev`, or `uv run uvicorn app.main:app` in `backend/`). `curl -N` the run with the Pepsi parsed brief and the demo org header to watch the events arrive one by one, then `curl` the offer with another org's id → 404.
- [ ] **Step 4:** Paste the two script outputs into the spec under "Real runs". Commit: `Add scripts.run_brief and record the demo-story offer on real data (#11)`.

### Task 7: Acceptance and PR

- [ ] **Step 1:** `pnpm check` from the repo root: backend, frontend and contract green. `pnpm types` gives no diff.
- [ ] **Step 2:** Tick #11's checklist and acceptance criteria with a targeted edit (`gh issue view 11 --json body`, then `gh issue edit 11 --body-file`). Never run `fresh-repo/create-issues.mjs`. Update this plan if the work changed it.
- [ ] **Step 3:** If #10 has merged, rebase per Global Constraints. Push and run `gh pr create` with "Closes #11", the Task 6 outputs, and a note for Marcu (#12, #13):
  - 8 steps, as running/done pairs; match and audit may interleave
  - over-budget creators are in Tier 1 with `included: false`
  - Hard Blocks and exclusion hits are in `excluded`
  - Tier 2 is empty until #18
  - no contract change
- [ ] **Step 4:** `gh pr checks --watch`. Fix any red check on the branch. When all are green, **stop and report the PR link**: the review pipeline merges.

## AC trace

| AC | Task |
|---|---|
| 1 `POST /api/briefs/run` streams every step with `step`, `status`, `detail`; the last event carries `offer_id` | 4, 5, 6 (Step 3) |
| 2 `GET /api/offers/{id}`: each Tier 1 creator with `median_views_10`, CPM, price, severity and evidence, plus the total | 2, 3, 6 |
| 3 Prices recompute from the raw inputs and sum to the total, to the cent | 3, 6 (`recompute: OK`) |
| 4 Real data: the demo creator hard-blocked with the real post link, not in the total, the total within the budget | 6 |
| 5 Saved with its organization and `source = brief`; another org's `X-Org-Id` → 404 | 2, 5 |
| 6 A failing step sends an error event and closes the stream; the run never hangs | 4 |

## Verification (end to end)

1. `uv run pytest -q` (offline), `uv run pyright` and `pnpm check` are green. `pnpm types` gives no diff.
2. `uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt` shows Selly hard-blocked with the real TikTok link, outside Tier 1, a total ≤ €40,000, and `recompute: OK`. The Glovo brief blocks Theo Zeciu.
3. `curl -N` on the running backend shows the events streaming one by one. `GET /api/offers/{id}` with another org's header returns 404.


## Build changes

What the build changed against this plan:

- **#10 merged mid-build** (PR #68, with review fix `ba854bf`). The branch was rebased onto `origin/main`. `asking_brand` now takes `(conn, org_id, …)`, and `asking.competitors` holds every catalog spelling of each rival. So `assemble_offer` takes `chips` and lists the chips, else the catalog's competitors, never the spellings (`test_offer_lists_competitors_not_their_spellings`).
- **The demo database's `offers` table predated five columns** (`category`, `competitors_json`, `cooldown_days`, `excluded_json`, `source_campaign_id`). The first real run failed at `save_offer`. They are now in `ADDED_COLUMNS` (`test_old_offers_table_gets_the_offer_columns`).
- **`step()`'s `detail` takes `(state, update)`**: `compute_pricing`'s detail needs the budget and Tier 1 from the state.
- **`stream_events` runs the graph in its own task** and reads its events from a queue. The timeout wraps the graph, never a `yield`, so it cannot cancel the SSE response. The stream stops at the first `error` event.
- **LangGraph 1.3.3 is a namespace package**, so pyright strict cannot see its types. Targeted ignores sit on the two imports, `add_node`, `compile` and `astream`. `InboundState` is a total `TypedDict`, and `run_inbound` starts it from four keys.
- **The org-header checks for `POST /api/briefs/run`** moved to `REAL_CASES` in `test_contract.py`, not `test_briefs_run.py`: the 37-operation coverage check reads that list.
- **`run_brief`'s docstring is unchanged**, so `contracts/openapi.json` and `frontend/lib/types.ts` do not change.
