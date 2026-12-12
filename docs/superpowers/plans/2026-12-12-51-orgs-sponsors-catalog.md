# Organizations, own brands and the sponsor catalog (issue #51) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules: no agent code reviews (skip any "final review" step); never merge (open the PR, get CI green, stop). Raul says when and which tasks run.

**Goal:** Make the Phase 2b setup endpoints real: the setup status, own brands, a sponsor suggestion from Gemini, and the sponsor catalog. Saving a sponsor reruns Layer 1, so an old post that names it lands in the ledger. The same suggestion is the LLM fallback of `expand_competitors` for an unknown brand in a brief.

**Architecture:** Every write goes through `services/orgs.py`, the same functions `seed_org.py` calls. A new shared category list (`config/categories.yaml`) constrains both the suggestion and saved sponsors. `ledger.redetect_org` reruns Layer 1 over the organization's stored posts, synchronously, after each catalog write. Built on top of #11's branch, so the fallback is wired into the inbound graph and checked end to end.

**Tech Stack:** Python 3.11, `uv`, FastAPI 0.168, Pydantic v2, SQLite, PyYAML (already used by `pricing.yaml`), Gemini through `services/llm.call_llm`, pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-51-orgs-sponsors-catalog-design.md` (written in Task 1 from the Context and Design sections below)

## Context

Issue #51 (S3, H6–H7) is Dev 1's first task of Slice 3: set up any organization in the UI. Marcu's #53 (Setup workspace) consumes these endpoints, and Gate S3 needs a new organization with brands and sponsors added by hand to run a brief.

What's true today (found while planning):
- **#51 comes next.** #11 (run endpoint, the offer) is being built on `be/11-run-endpoint-offer` in `D:\Hackstage\deal-os-11`. This branch was cut at its `2069719` (Tasks 4–5 done: the graph and `POST /api/briefs/run`); #11's Tasks 6–7 are still open. #10 is PR #68, still open. In the plan's order, #51 and then #52 follow.
- **Already real:** `POST /api/orgs` and `GET /api/orgs` (`api/orgs.py`, tested in `test_org_scope.py`).
- **Still stubs:** `GET /api/orgs/{id}` (setup status), `api/entities.py`, `api/sponsors.py`. `POST /api/sponsors/import` stays a stub until #52.
- **The contract already fits:** `SetupStatus`, `Entity`, `EntityCreate`, `Sponsor`, `SponsorCreate`, `SponsorUpdate` (`None` = unchanged), `SponsorSuggestRequest` and `CompetitorExpansion` (with `category` and `name_variants`) all exist in `schemas.py`. So there are **no shared file changes** and `pnpm types` gives no diff.
- **`services/orgs.py` has** `create_org`, `add_entity` (returns `(entity, created)`), `add_sponsor` (an upsert by brand), `find_sponsor` (fold plus prefix match), `fold`, `catalog_categories` and `import_sponsors_csv`. `seed_org.py` calls `create_org`, `add_entity`, `import_creators_csv` and `import_sponsors_csv` (which calls `add_sponsor`).
- **The brand dictionary is the catalog.** `detection.org_brands` builds Layer 1's terms from `brand_terms.csv` plus each catalog row's `name_variants_json`. Saving a sponsor's variants in `sponsor_catalog` is the dictionary write; no file is written. `ledger.detect_creator` reruns Layer 1 for one creator, upserts the rows and prunes the rows it no longer finds. It downloads TikTok covers for newly found posts (cached on disk, never raises).
- **No shared category list exists.** Categories live only in each organization's catalog. The seed (`backend/seed/brands.csv`) has 18, although the plan says 16: telecom, banking, ecommerce, grocery_retail, food_delivery, quick_service_restaurants, soft_drinks, energy_drinks, beer, betting, ride_hailing, cars, coffee, tickets, smartphones, beauty, audio, hotels.
- **`expand_competitors(conn, org_id, brand)`** (`graphs/inbound.py`) reads only the catalog and returns `None` for an unknown brand.
- **The FK pragma is on** (`connect()`), and `creators.entity_id` and `productions.entity_id` reference `entities`.
- **Real data (demo org id 1, 120 posts):** Costi Max's TikTok `https://www.tiktok.com/@costimax23/video/7714680447741054230` (2026-12-02, paid flag) names eMAG **and Braun**. Braun is not in the catalog, so the ledger has only eMAG. That makes it the "old post that names it" for the Done-when check. The demo org has 20 seeded creators still `pending` (not ingested) and 7 `ready`.
- **Test helpers:** `test_ledger.youtube_post` / `make_creator_with_posts` (YouTube posts need no cover download), `test_briefs_api.FakeClient` and the `use_llm` dependency override.

---

## Design (→ spec file)

**Intent.** The product must not depend on the hackathon's data. A brand-new organization types in its own brands and sponsors. A sponsor the seed never heard of gets a sensible suggestion, and saving it immediately makes the evidence ledger see that brand in posts already stored. A brief for a brand outside the catalog still gets competitors, so its Hard Blocks still fire.

**Goals:** the eight acceptance criteria of #51. **Non-goals:** creators added through the API, indexing and CSV import endpoints (#52); the Setup UI (#53); an API for the category list (it would change the contract); editing `internal_assets.yaml`. **Anti-goals:**
- another organization's rows visible or changed
- a saved sponsor whose old posts stay out of the ledger
- a category outside the shared list, which breaks competitor and Vault matching
- an unknown brand in a brief silently treated as having no competitors
- a deleted own brand leaving creators that point at nothing

**Approaches** (Raul picked the recommended option each time)
- **Branch: on top of #11 (chosen).** #51 wires the fallback into #11's graph node and fakes the LLM in #11's tests, and the unknown-brand brief is checked end to end. Rejected: from `main`. The fallback would be tested only as a function, and #11's graph would call Gemini in tests after both merged.
- **Layer 1 rerun: in the save request (chosen).** The ledger is updated when the save returns. Rejected: a background task, which has no status to show and makes the tests wait.
- **Categories: a fixed shared list (chosen).** The suggestion must use it and saving rejects anything else. Rejected: a list for suggestions only, which lets categories drift per organization.
- **Deleting an own brand in use: refuse with 409 (chosen).** Rejected: detaching its creators and productions silently.

**Decisions** (Raul's where marked, otherwise my calls)
1. **Shared categories (Raul).** `backend/config/categories.yaml` holds the 18 seed categories in the order above, as a top-level list. `app/config.load_categories() -> tuple[str, ...]` is cached and follows `load_pricing`'s pattern. `add_sponsor` and `update_sponsor` raise `UnknownCategoryError` when `category` or any `adjacent_categories` entry is not in the list. The API maps that to 422 `"Unknown category: {name}"`. `import_sponsors_csv` turns it into a skipped row with `"row N: unknown category {name}"`.
2. **The suggestion.** `suggest_sponsor(brand, *, client=None) -> CompetitorExpansion` lives in `services/orgs.py`. It calls `call_llm("expand_competitors", brand, SponsorSuggestion, variables={"categories": ...})`.
   - `SponsorSuggestion` subclasses `CompetitorExpansion` locally in `orgs.py` (not `schemas.py`). Its validators require `category` in the list and `0 < cooldown_days <= 365`. A failure goes back to the model through `call_llm`'s one retry, and a second failure is `LlmValidationError` → 502.
   - After validation the function cleans up:
     - adjacent categories are kept only if they are in the list and are not the category itself
     - competitors are deduped by `fold`, and the brand itself is dropped
     - name variants are deduped by `fold`, with the brand first
   - It takes no organization context, so the cache entry is shared across orgs and between the endpoint and the brief run.
   - A blank brand gives 422 `"Type a brand name"` with no LLM call.
3. **Prompt `app/prompts/expand_competitors.md`:**
   - the Romanian market
   - `category`: exactly one of `{categories}`
   - `competitors`: 2–8 direct competitors active in Romania, brand names only
   - `adjacent_categories`: from the same list, can be empty
   - `cooldown_days`: 60 unless the brand is known for longer exclusivity, between 30 and 180
   - `name_variants`: spellings and handles as they appear in Romanian posts (without `@`), product lines such as "Pepsi Max", never generic words
   - JSON only
4. **Unknown brand in a brief (the AC's "same call").** `expand_competitors(conn, org_id, brand, *, client=None)` returns the catalog entry when `find_sponsor` hits, otherwise `suggest_sponsor(brand, client=client)`. An LLM error is not swallowed: the `expand_competitors` step sends an error event and the run stops. A missed competitor would hide a Hard Block. Nothing is written to the catalog; saving stays the user's choice. #11's graph carries the client in its state (`llm`), and `POST /api/briefs/run` injects it with `Depends(fast_llm)`. The step's `done` detail gets ` · suggested by the model: not in the catalog` appended.
5. **Sponsor writes.**
   - **POST:** 409 `"{brand} is already in the catalog"` if a catalog brand matches by `fold` (only the brand, not its variants). Otherwise it calls `add_sponsor` → 201.
   - **PATCH:** `update_sponsor` merges the non-`None` fields. 404 if the id is not in the org; 409 if a rename collides with another brand by `fold`.
   - **DELETE:** `delete_sponsor` → 204, or 404.
   - **GET:** the list is ordered by brand (case-insensitive).
   - Each POST, PATCH and DELETE then calls `ledger.redetect_org(conn, org_id)` before it returns (Raul: synchronous). A rename prunes the old brand's Layer 1 rows and writes the new one's. A delete prunes them. Rows from other detectors are never touched.
6. **Entities.**
   - **GET:** the list is ordered by name (case-insensitive).
   - **POST:** 409 `"{name} already exists"` when `add_entity` returns `created == False`, otherwise 201.
   - **DELETE:** 404 if the entity is not in the org. 409 `"{name} is still used by {c} creators and {p} productions"` if anything references it (Raul). Otherwise 204.
7. **Setup status.** `setup_status(conn, org_id) -> SetupStatus` returns counts by `org_id` from `entities`, `creators` and `sponsor_catalog`. `creators_indexing` counts `index_status IN ('pending', 'indexing')`. On real data the demo org shows 20, because its seeded creators are not ingested yet. That matches the database.
8. **LLM errors on the API.** A context manager `llm_http_errors()` in `api/deps.py` maps `CacheMissError` → 503 (demo-mode text), `LlmConfigError` → 503 and `LlmError` → 502. `briefs.parse_brief` moves to it unchanged, and `suggest_sponsor` uses it.

---

## Global Constraints

- Python only through `uv run` from `backend/`. `ruff`, `pyright` strict and `pytest` stay green. `pnpm check` is green before the PR.
- No shared file changes (`schemas.py`, `contracts/`, `.env.example`, root `package.json`). If one turns out to be needed, stop and ask Raul to tell Marcu first.
- Every read and write is scoped by `org_id`. Another org's id gives 404, never 403 and never the row.
- Tests never touch the network or the real `data/`: use `FakeClient` for the LLM and `youtube_post` for ledger tests (no cover downloads).
- The endpoints write through `services/orgs.py` (`create_org`, `add_entity`, `add_sponsor`): the same functions `seed_org.py` uses.
- Never force-push. The branch starts from `be/11-run-endpoint-offer`. Before Task 6, rebase onto #11's finished branch (local, unpushed). Once #11 merges, run `git rebase --onto origin/main be/11-run-endpoint-offer` before the first push.

## Review Focus

1. **A brand that fits no category** (for example "IKEA"): if the model answers twice with an unlisted category, the suggestion is 502 with the validation text, not a 500. Test in Task 2.
2. **A duplicate typed differently** ("pepsi" or "Pépsi" when "Pepsi" exists): POST is 409, and so is PATCH renaming onto it. Tests in Task 4.
3. **A rename** (PATCH brand "Braun" → "Braun Romania" with no variants): the old brand's Layer 1 rows disappear, and the new name's are written. Test in Task 5.
4. **Another org's ids** on PATCH or DELETE of a sponsor or entity give 404, and that org's ledger and catalog are unchanged. `redetect_org` touches only its own org's creators. Tests in Tasks 3, 4 and 5.
5. **Deleting a sponsor** removes only its `layer1_text` rows. A row from another detector for the same brand stays. Test in Task 5.

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/config/categories.yaml` (new) | The 18 shared categories |
| `backend/app/config.py` | + `load_categories()` |
| `backend/app/prompts/expand_competitors.md` (new) | The suggestion prompt (Decision 3) |
| `backend/app/services/orgs.py` | + `UnknownCategoryError`, `SponsorSuggestion`, `suggest_sponsor`, `list_entities`, `delete_entity`, `setup_status`, `list_sponsors`, `sponsor_by_brand`, `update_sponsor`, `delete_sponsor`; category check in `add_sponsor` and the import |
| `backend/app/services/ledger.py` | + `redetect_org` |
| `backend/app/api/deps.py` | + `llm_http_errors()` |
| `backend/app/api/orgs.py`, `entities.py`, `sponsors.py`, `briefs.py` | Real routes |
| `backend/app/graphs/inbound.py` | `expand_competitors` fallback; the `llm` state key |
| Tests | `test_categories.py`, `test_sponsors_api.py`, `test_entities_api.py` (new); `test_orgs_service.py`, `test_org_scope.py`, `test_contract.py`, `test_inbound*.py`, `test_briefs_run.py` |

---

### Task 1: Worktree, branch and docs

- [x] **Step 1:** From `D:\Hackstage\deal-os`, run `git worktree add ../deal-os-51 -b be/51-orgs-sponsors-catalog be/11-run-endpoint-offer`. One agent per tree: #11 is being built in `deal-os-11`.
- [ ] **Step 2:** Write the spec `docs/superpowers/specs/2026-12-12-51-orgs-sponsors-catalog-design.md` (the Context and Design sections) and this plan as `docs/superpowers/plans/2026-12-12-51-orgs-sponsors-catalog.md`. Commit both by path: `Plan issue #51: organizations, own brands and the sponsor catalog`.

### Task 2: Shared categories and `POST /api/sponsors/suggest` (AC 3)

**Files:** Create `config/categories.yaml`, `app/prompts/expand_competitors.md`, `tests/test_categories.py`, `tests/test_sponsors_api.py`. Modify `app/config.py`, `app/services/orgs.py`, `app/api/deps.py`, `app/api/briefs.py`, `app/api/sponsors.py`, `tests/test_contract.py`.

**Produces:**
```python
# config.py
def load_categories() -> tuple[str, ...]
# orgs.py
class UnknownCategoryError(ValueError): ...       # args[0] = the category
class SponsorSuggestion(CompetitorExpansion): ... # validators, Decision 2
def suggest_sponsor(brand: str, *, client: ModelClient | None = None) -> CompetitorExpansion
# deps.py
@contextmanager
def llm_http_errors() -> Iterator[None]
```

- [x] **Step 1: Failing tests.**
  - `test_categories.py::test_shared_list_is_the_seed_categories`: `set(load_categories()) == {r["category"] for r in csv rows of seed/brands.csv}` and `len(load_categories()) == 18`.
  - `test_sponsors_api.py`, with a `FakeClient` returning the JSON for `{"category": "beauty", "competitors": ["Philips", "Braun", "Remington"], "adjacent_categories": ["beauty", "ecommerce", "toys"], "cooldown_days": 60, "name_variants": ["braun", "Braun Romania"]}`:
    - `test_suggest_returns_a_cleaned_expansion`: `POST /api/sponsors/suggest {"brand": "Braun"}` → 200 with `category == "beauty"`, `competitors == ["Philips", "Remington"]`, `adjacent_categories == ["ecommerce"]` and `name_variants == ["Braun", "Braun Romania"]`.
    - `test_suggest_retries_an_unlisted_category_then_502s`: the fake answers `category: "furniture"` twice → 502. The fake saw 2 calls, and the second user text contains `"failed validation"`.
    - `test_suggest_blank_brand_is_422_without_llm`: `{"brand": "  "}` → 422 `"Type a brand name"`, with 0 calls on the fake.
    - `test_suggest_llm_errors_map`: `LlmConfigError` → 503, `LlmError` → 502.
- [x] **Step 2:** `uv run pytest tests/test_categories.py tests/test_sponsors_api.py -q`. Expected: FAIL.
- [x] **Step 3:** Implement Decisions 1–3 and 8. `briefs.parse_brief` switches to `llm_http_errors()`, and `test_briefs_api.py` still passes unchanged. In `test_contract.py`, move `POST /api/sponsors/suggest` from `JSON_CASES` to `REAL_CASES`.
- [x] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS.
- [x] **Step 5:** Commit: `Suggest a sponsor from its name, on a shared category list (#51)`.

### Task 3: Own brands and the setup status (AC 1, AC 2, AC 7)

**Files:** Create `tests/test_entities_api.py`. Modify `app/services/orgs.py`, `app/api/entities.py`, `app/api/orgs.py`, `tests/test_org_scope.py` (if it asserts the stub), `tests/test_contract.py`.

**Produces:**
```python
class EntityInUseError(ValueError): ...   # .name, .creators, .productions
def list_entities(conn, org_id: int) -> list[Entity]
def delete_entity(conn, org_id: int, entity_id: int) -> bool   # False = not in org; raises EntityInUseError
def setup_status(conn, org_id: int) -> SetupStatus             # assumes the org exists
```

- [x] **Step 1: Failing tests** (in `test_entities_api.py`):
  - `test_entities_crud_in_the_header_org`: POST `{"name": "Vidra Productions", "kind": "production_company"}` → 201 with that body plus an id. GET lists it. A second POST with the same name → 409 `"Vidra Productions already exists"`. DELETE → 204, then GET → `[]`.
  - `test_entities_are_org_scoped`: an entity in org B is not in org A's GET. DELETE with org A's header → 404, and the row still exists.
  - `test_delete_entity_in_use_is_409`: a creator with that `entity_id` → 409 `"Selly Media Network is still used by 1 creators and 0 productions"`, and the row stays.
  - `test_bad_kind_is_422`: `kind: "brand"` → 422.
  - `test_setup_status_matches_the_database`: in org A, 2 entities, 3 creators (one `ready`, one `indexing`, one `pending` through `UPDATE`) and 2 sponsors; org B has 1 of each. `GET /api/orgs/{A}` == `SetupStatus(organization=A, entities_count=2, creators_count=3, sponsors_count=2, creators_indexing=2)`.
  - `test_endpoints_use_the_seed_functions` (AC 7): `app.api.orgs.create_org is scripts.seed_org.create_org` and `app.api.entities.add_entity is scripts.seed_org.add_entity`. Task 4 adds the sponsor check.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement Decisions 6 and 7. In `test_contract.py`, move `GET /api/orgs/{org_id}` and the three entity cases to `REAL_CASES`.
- [x] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [x] **Step 5:** Commit: `Own brands and the setup status per organization (#51)`.

### Task 4: The sponsor catalog (AC 5)

**Files:** Modify `app/services/orgs.py`, `app/api/sponsors.py`, `tests/test_sponsors_api.py`, `tests/test_orgs_service.py`, `tests/test_contract.py`.

**Produces:**
```python
class SponsorExistsError(ValueError): ...
def list_sponsors(conn, org_id: int) -> list[Sponsor]
def sponsor_by_brand(conn, org_id: int, brand: str) -> Sponsor | None   # fold-equal on brand only
def update_sponsor(conn, org_id: int, sponsor_id: int, data: SponsorUpdate) -> Sponsor | None
    # None = not in org; raises SponsorExistsError, UnknownCategoryError
def delete_sponsor(conn, org_id: int, sponsor_id: int) -> bool
```
`add_sponsor` also raises `UnknownCategoryError` (Decision 1).

- [x] **Step 1: Failing tests.**
  - `test_sponsor_crud_stores_the_partner_flag`: POST `{"brand": "Braun", "category": "beauty", "competitors": ["Philips"], "is_ecosystem_partner": true, "name_variants": ["Braun"]}` → 201 with `is_ecosystem_partner is True`. GET lists it. PATCH `{"cooldown_days": 90}` → 200, with 90 and every other field unchanged. DELETE → 204, then GET → `[]`.
  - `test_duplicate_brand_is_409`: "Pepsi" exists; POST "pépsi" → 409 `"pépsi is already in the catalog"`. PATCH renaming another sponsor to "PEPSI" → 409.
  - `test_unknown_category_is_422`: POST `category: "furniture"` → 422 `"Unknown category: furniture"`. So is PATCH `adjacent_categories: ["toys"]`.
  - `test_sponsors_are_org_scoped`: org B's sponsor is not in org A's GET. PATCH or DELETE of it with org A's header → 404, and it is unchanged.
  - In `test_entities_api.py::test_endpoints_use_the_seed_functions`, add `app.api.sponsors.add_sponsor is app.services.orgs.add_sponsor` (it is the function `import_sponsors_csv` calls for `seed_org.py`).
  - `test_orgs_service.py::test_import_skips_unknown_category`: a CSV row with category `furniture` → `skipped == 1`, with errors `["row 1: unknown category furniture"]`.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement Decision 5 without the rerun (Task 5 adds it). Run the full suite. If any existing test saves a category outside the list, change it to a listed one (`soft_drinks`, `food_delivery`...). In `test_contract.py`, move the GET, POST, PATCH and DELETE sponsor cases to `REAL_CASES`. Leave `/api/sponsors/import` as a stub.
- [x] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [x] **Step 5:** Commit: `The sponsor catalog per organization, with the partner flag (#51)`.

### Task 5: Saving a sponsor reruns Layer 1 (AC 6)

**Files:** Modify `app/services/ledger.py`, `app/api/sponsors.py`, `tests/test_sponsors_api.py`, `tests/test_ledger.py`.

**Produces:**
```python
def redetect_org(conn, org_id: int, *, http: httpx2.Client | None = None) -> list[DetectReport]
    # loads org_brands + disclosures once, detect_creator for every creator of the org (ORDER BY id)
```

- [x] **Step 1: Failing tests.** Seed: org A has a creator with `youtube_post("y1", title="Vlog cu Braun #ad")` and an existing Layer 1 run (nothing found). Org B has the same post on its own creator.
  - `test_saving_a_sponsor_puts_old_posts_in_the_ledger`: POST Braun (`name_variants: ["Braun Romania"]`) → org A's `brand_exposures` has one `layer1_text` row with brand `Braun`, `paid_ad`, and `evidence_url` = the post URL. Org B has none.
  - `test_a_variant_alone_is_matched`: the post says "Braun Romania #ad" and the sponsor is "Braun Ro" with variant "Braun Romania" → a row with brand `Braun Ro`.
  - `test_rename_moves_the_rows`: PATCH `brand: "Braun Romania"` with no variants, on a post naming only "Braun" → the `Braun` row is gone and no `Braun Romania` row is written.
  - `test_delete_prunes_only_layer1`: insert a `detector = 'layer2_audio'` Braun row on the same post. DELETE Braun → the `layer1_text` row is gone and the `layer2_audio` row stays.
  - `test_ledger.py::test_redetect_org_covers_every_creator_in_the_org_only`: two creators in A and one in B → returns 2 reports.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement `redetect_org`. Call it in the POST, PATCH and DELETE routes after the service call succeeds.
- [x] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [x] **Step 5:** Commit: `Rerun Layer 1 over the organization's posts when the catalog changes (#51)`.

### Task 6: An unknown brand in a brief gets competitors (AC 4)

**Precondition:** #11's Tasks 4–5 (graph, `run_inbound`, `POST /api/briefs/run`) are committed. They were when this branch was cut. Rebase this local branch onto the latest `be/11-run-endpoint-offer`, or onto `origin/main` if #11 has merged. Run `uv run pytest -q`: it should PASS.

**Files:** Modify `app/graphs/inbound.py`, `app/api/briefs.py`, `tests/test_inbound.py` (or wherever #10/#11 test `expand_competitors`), `tests/test_inbound_graph.py`, `tests/test_briefs_run.py`.

**Consumes:** `suggest_sponsor` (Task 2); #11's `InboundState`, `run_inbound` and the `expand_competitors` node.
**Produces:** `expand_competitors(conn, org_id, brand, *, client: ModelClient | None = None) -> CompetitorExpansion | None`. `InboundState` gains `llm: ModelClient`, and `run_inbound(..., llm: ModelClient)`.

- [x] **Step 1: Failing tests.**
  - `test_expand_known_brand_makes_no_llm_call`: "Pepsi" in the catalog → the catalog values, and a fake that raises `AssertionError` is never called.
  - `test_expand_unknown_brand_uses_the_suggestion`: "Braun" not in the catalog, with Task 2's fake → `competitors == ["Philips", "Remington"]`, the same as `suggest_sponsor("Braun", client=fake)`.
  - `test_run_unknown_brand_gets_competitors` (graph or endpoint): a brief for Braun, where one creator has a `paid_ad` for Philips 5 days old → the `expand_competitors` `done` detail ends with `" · suggested by the model: not in the catalog"`, the offer's `competitors == ["Philips", "Remington"]`, and that creator is `hard_block` in `excluded`.
  - `test_run_llm_failure_at_expand_ends_the_stream`: the fake raises `LlmError("Gemini rate limit: try again in a minute")` → the last event is `{step: "expand_competitors", status: "error"}` and no offer is saved.
  - Update #11's tests that run an unknown brand (for example the fresh-org run) to inject a fake. No test may reach `client_for`.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement Decision 4. `run_brief` gets `llm: Annotated[ModelClient, Depends(fast_llm)]`.
- [x] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS.
- [x] **Step 5:** Commit: `Suggest competitors for a brief brand that is not in the catalog (#51)`.

### Task 7: Real data, acceptance and PR (Done when, AC 1–8)

- [x] **Step 1:** Start the backend (`uv run uvicorn app.main:app` in `backend/`) on the real database. Check each item with `curl` and `X-Org-Id: 1`:
  - `GET /api/orgs/1` equals the counts from a read-only SQL query on `data/deal_os.db`
  - `POST /api/sponsors/suggest {"brand":"Braun"}` (real Gemini) → a category from the list, competitors and variants
  - before the save: `GET /api/creators/{Costi Max id}` has no Braun exposure
  - `POST /api/sponsors` with that suggestion, edited by hand (`cooldown_days` 90) → 201. `GET /api/creators/{Costi Max id}` now shows a Braun `paid_ad` on `https://www.tiktok.com/@costimax23/video/7714680447741054230` (2026-12-02)
  - a parsed brief for Braun through `POST /api/briefs/run` → `expand_competitors` uses the catalog entry (no "suggested" note)
  - `DELETE` Braun → the exposure is gone (the demo data is back as seeded). Run the Braun brief again → the "suggested by the model" note appears and the offer has competitors
  - `POST /api/orgs {"name":"Setup Check Agency"}` → add and delete an own brand, add a sponsor; org 1's `GET /api/sponsors` and `/api/entities` do not show them
- [x] **Step 2:** Paste the outputs into the spec under "Real runs". `pnpm check` from the repo root is green, and `pnpm types` gives no diff. Commit: `Record the #51 setup endpoints on real data (#51)`.
- [ ] **Step 3:** Tick #51's checklist and acceptance criteria with a targeted edit (`gh issue view 51 --json body`, then `gh issue edit 51 --body-file`). Never run `fresh-repo/create-issues.mjs`. Update this plan if the work changed it.
- [ ] **Step 4:** If #11 has merged, rebase per Global Constraints. Push and run `gh pr create` with "Closes #51", the real-run outputs, and a note for Marcu (#53):
  - the 18 categories, and 422 `"Unknown category: x"` for anything else
  - 409 messages for duplicates and for an own brand in use
  - the sponsor save returns once the ledger is updated
  - suggest errors: 502 or 503 with a readable `detail`
  - no contract change
- [ ] **Step 5:** `gh pr checks --watch`. Fix any red check on the branch. When all are green, **stop and report the PR link**: the review pipeline merges.

## Build changes

What the build did differently from the tasks above, with the reason.

- **Rebased first, then onto `main`.** #11 finished locally (`be/11-run-endpoint-offer` at `2c98396`) before Task 2, so the branch was rebased onto it then, rather than before Task 6. #71 merged before the push, so the branch went onto `origin/main` (`git rebase --onto origin/main 2c98396`). #71's review fix conflicted in `_expand_node` and `run_inbound`; both sides were kept (the creator snapshot and `cancelled`, plus `llm` and `suggested`).
- **Seed fix (Task 2).** `seed/brands.csv` had `Moxy Bucharest Old Town` with adjacent category `travel`, which is not one of the 18. The category check made the seed import skip it, so `travel` was dropped from that row. No catalog brand is in `travel`, so it matched nothing.
- **Suggest is org-scoped (Task 2).** `POST /api/sponsors/suggest` takes `X-Org-Id` (unused by the call) like every other scoped route, so the contract test's 400/404 checks hold. Its contract case sends a blank brand (422), so it never calls the LLM.
- **`use_llm` moved to `conftest.py`**, shared by the brief and sponsor tests. A new autouse guard there replaces `client_for` with a client that fails the test, so no test can reach Gemini.
- **Blank brand on POST and PATCH `/api/sponsors` → 422 `"Type a brand name"`** (Task 4), the same text as the suggestion.
- **The expand step's detail (Task 6)** says `from the model` instead of `from the catalog` when the brand was suggested, then appends the note: `5 competitors from the model: … · 60-day cooldown · suggested by the model: not in the catalog`.
- **`scripts/audit.py`** gets the suggestion for an unknown brand too (it calls `expand_competitors`), and labels the brand with `find_sponsor` rather than by whether an expansion came back.
- **Route function names kept** (`list_entities`, `delete_entity`, `list_sponsors`) so the OpenAPI operation ids and `frontend/lib/types.ts` do not change.

## AC trace

| AC | Task |
|---|---|
| 1 `POST`/`GET /api/orgs`; `GET /api/orgs/{id}` counts match the database | 3 (create and list are already real and tested), 7 |
| 2 Entities CRUD in `X-Org-Id` only; name and kind | 3 |
| 3 Suggest for a non-seed brand: validated `CompetitorExpansion`, category from the shared list | 2, 7 |
| 4 A brief for an unknown brand runs through the same call and gets competitors | 6, 7 |
| 5 Sponsors CRUD on the org's catalog only, with the partner flag | 4 |
| 6 After a save, the variants are in the dictionary, Layer 1 reran, the old post is in the ledger | 5, 7 |
| 7 The endpoints call the same `services/orgs.py` functions as `seed_org.py` | 3, 4 (`test_endpoints_use_the_seed_functions`) |
| 8 `pnpm check:types` and `pnpm check:be` pass | 7 |

## Verification (end to end)

1. `uv run pytest -q` (offline), `uv run pyright` and `pnpm check` are green. `pnpm types` gives no diff.
2. On the running backend with the real database: Braun is suggested, saved, and Costi Max's 2026-12-02 TikTok appears as a Braun `paid_ad`. Deleting Braun removes that row again.
3. A Braun brief run gets the model's competitors while Braun is not in the catalog, and the catalog's once it is.
4. A new organization's own brands and sponsors never show under org 1, and the reverse.
