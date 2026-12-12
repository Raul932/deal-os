# Organizations, own brands and the sponsor catalog (issue #51): design

Implementation plan: `docs/superpowers/plans/2026-12-12-51-orgs-sponsors-catalog.md`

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

## Design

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

## Real runs

2026-12-12, backend on `be/51-orgs-sponsors-catalog` (port 8051), the shared `data/deal_os.db`, real Gemini (fast tier), `X-Org-Id: 1`.

**AC 1: setup status matches the database.** A read-only SQL query on `data/deal_os.db` gives org 1: entities 3, creators 27, sponsors 68, creators `pending`/`indexing` 20. `GET /api/orgs/1`:

```json
{"organization":{"id":1,"name":"Global Records Group","slug":"global-records-group","created_at":"2026-12-12T08:47:27.536739Z"},"entities_count":3,"creators_count":27,"sponsors_count":68,"creators_indexing":20}
```

**AC 3: suggestion for a brand outside the seed.** `POST /api/sponsors/suggest {"brand":"Braun"}`:

```json
{"category":"beauty","competitors":["Philips","Remington","Rowenta","BaByliss","Dyson"],"adjacent_categories":[],"cooldown_days":60,"name_variants":["Braun","Braun Romania","Braun Beauty","Braun Silk-expert","Braun Silk-epil","Braun Series","braunro"]}
```

**AC 6: saving reruns Layer 1, and the old post enters the ledger.** Costi Max (creator 21) before the save: only `eMAG paid_ad` on `https://www.tiktok.com/@costimax23/video/7714680447741054230` (2026-12-02T12:20:27Z). `POST /api/sponsors` with the suggestion, `cooldown_days` changed to 90 by hand → `201` in 3.1 s (the Layer 1 rerun over org 1 included). After it, the same post has two rows:

```
('Braun', 'paid_ad', 'https://www.tiktok.com/@costimax23/video/7714680447741054230', '2026-12-02T12:20:27Z')
('eMAG',  'paid_ad', 'https://www.tiktok.com/@costimax23/video/7714680447741054230', '2026-12-02T12:20:27Z')
```

**AC 4: a brief for Braun.** `POST /api/briefs/run` (budget €20,000, beauty, RO) with Braun in the catalog, `expand_competitors` done:

```
5 competitors from the catalog: Philips, Remington, Rowenta, BaByliss, Dyson · 90-day cooldown
```

`DELETE /api/sponsors/69` → `204`. Costi Max's post is back to `eMAG` only, so the demo data is as seeded (68 sponsors). The same brief again:

```
5 competitors from the model: Philips, Remington, Rowenta, BaByliss, Dyson · 60-day cooldown · suggested by the model: not in the catalog
```

Offer 5 has `competitors == ['Philips', 'Remington', 'Rowenta', 'BaByliss', 'Dyson']`. No org 1 creator has a paid post for those brands, so `excluded` is empty. The runs saved offers 4 and 5 in org 1.

**AC 2, AC 5: a new organization.** `POST /api/orgs {"name":"Setup Check Agency"}` → id 3. In org 3: an own brand "Check Label" created (201) and deleted (204), a sponsor "Check Brand" (coffee) saved (201), a sponsor in `furniture` → `422 {"detail":"Unknown category: furniture"}`. `GET /api/orgs/3` → entities 0, creators 0, sponsors 1. Org 1's `GET /api/sponsors` and `GET /api/entities` contain no "Check" row, and `DELETE /api/entities/4` (org 3's id) with `X-Org-Id: 1` → `404`. Org 3 stays in the shared database.

**AC 8.** `pnpm check` from the repo root: ruff and pyright clean, 394 backend tests (after the rebase onto `main`), 89 frontend tests, the build compiles. `pnpm types` gives no diff.
