# R5 (#162) · Catalog suggestions: implementation plan

Spec: `docs/superpowers/specs/2026-12-13-162-catalog-suggestions-design.md`.
Branch: `fe/162-catalog-suggestions` (from `origin/fe/158-radar-real-numbers`, PR #186).
Worktree: `C:\Users\Emanuel Marcu\Documents\Github\deal-os-162`.

Acceptance criteria:
- **AC 1** Approving a suggestion adds the brand with competitors; the next scan shows its
  competitor cards.
- **AC 2** No campaign on real data shows a raw handle as its brand after approval.
- **W1** (What to build 1) The Chrome file is imported as suggestions a rep approves on the
  Sponsors screen (brand, category, competitors, handles as name variants).
- **W2** (What to build 2) Campaign brands not in the catalog get a suggestion from the
  existing sponsor suggestion LLM (Pydantic-validated, cached).

Every step: test first (red), then the code (green). Backend commands run from
`backend/` in the worktree; frontend commands from the worktree root.

## 1. Table and schemas (W1)

- `backend/app/models/db.py`: `catalog_suggestions` table + add it to the table list
  (`CREATE TABLE IF NOT EXISTS`, so existing DBs get it).
- `backend/app/models/schemas.py`: `CatalogSuggestion`, `SuggestionApproval`,
  `SuggestionSource = Literal["chrome", "model"]`.
- Test: `tests/test_catalog_suggestions.py::test_table_exists` (create_tables on a temp DB).

## 2. File import (W1)

- `backend/app/services/catalog_suggestions.py`: `suggestions_file()`,
  `import_suggestions(conn, org_id, items, warnings) -> int`, `import_suggestions_file(...)`.
  Name variants = brand + `brand_contacts.handles_json` of rows with the same `brand_key`.
  Unknown category → NULL. Upsert on (org_id, brand) changes content of `pending` rows only.
- Tests (`tests/test_catalog_suggestions.py`): a row with handles gets them as variants; a
  null or unknown category is stored as NULL; a row without brand or competitors is skipped
  with a warning; a re-import keeps `dismissed` and `approved`; a missing file gives 0.

## 3. List with campaign link (W1)

- `list_suggestions(conn, org_id) -> list[CatalogSuggestion]`: pending, brand not found by
  `find_sponsor`; `campaign_brand` = the first current campaign brand (`campaigns` table)
  the suggestion covers (`covers(suggestion, handle)`: fold equal to a variant, or same
  `brand_key` as the brand). Linked rows first, then by brand (case-insensitive).
- Tests: a suggestion for a catalog brand is not listed; `getsmileprovide` campaign links to
  Smile Provide through the handle variant; `larocheposay` links to La Roche-Posay by key;
  order is linked first.

## 4. Approve and dismiss (AC 1, W1)

- `approve_suggestion(conn, org_id, suggestion_id, body) -> Sponsor`: brand/category from the
  body or the row; raises `SuggestionNotFound`, `MissingCategory`, `UnknownCategoryError`,
  `SponsorExistsError`; drops variants `sponsor_clash` reports; `add_sponsor`; status
  `approved`. `dismiss_suggestion(...) -> bool`.
- `backend/app/api/sponsors.py`: `GET /sponsors/suggestions`,
  `POST /sponsors/suggestions/{id}/approve` (201, then `redetect_org`),
  `POST /sponsors/suggestions/{id}/dismiss` (204). Register before `/sponsors/{sponsor_id}`.
- Tests `tests/test_catalog_suggestions_api.py`: approve creates the sponsor with the
  competitors and variants and returns 201; 422 without a category; 404 for a dismissed or
  other-org id; 409 when the brand exists; dismiss hides it from the list; after approve a
  handle ledger row (`detect_unknown_brand` row for `@getsmileprovide`) is re-detected as
  `Smile Provide` with its category.

## 5. Campaign names from the catalog (AC 2)

- `backend/app/graphs/radar.py::load_paid_posts`: group key brand = `find_sponsor(raw).brand`
  when found (sponsors loaded once, `match_sponsor`), else the raw brand.
- Test `tests/test_radar_graph.py::test_paid_posts_use_catalog_name_for_a_handle`: a ledger
  row `getsmileprovide` plus a catalog entry with that variant gives one campaign
  `Smile Provide`.

## 6. Scan step `suggest_sponsors` (W2, AC 1)

- `backend/app/graphs/radar.py`: fifth step after `save_scan`, runs only with `save=True`:
  `import_suggestions_file`, then `suggest_for_campaigns(conn, org_id, brands, llm)` in the
  service: for each campaign brand with no `find_sponsor` match and no covering suggestion in
  any status, `orgs.suggest_sponsor(brand, client=llm)`; display brand = first variant not
  matching `[a-z0-9._]+` else the handle; handle kept as a variant; source `model`; an
  `LlmError` is skipped and counted. Detail: "N suggestions imported, M from the model,
  K failed".
- Tests (fake `ModelClient` as in `tests/test_orgs_service.py`): an uncovered handle gets one
  model suggestion; a covered or dismissed handle gets no call; an `LlmError` does not fail
  the scan; a dry run (`save=False`) writes nothing. Update the step-list assertions in
  `tests/test_radar_graph.py` if any.

## 7. Contract (W1)

- `pnpm types`; add `contracts/mocks/catalog_suggestions.json` (two rows, one linked).

## 8. Frontend (W1, AC 1)

Read `frontend/AGENTS.md` and the Next docs it points to first.
- `frontend/lib/setup.ts`: `CatalogSuggestion` type alias, `suggestionSourceLabel`,
  `splitSuggestions(list)` → `{linked, rest}`. Tests in `frontend/lib/setup.test.ts`.
- `frontend/components/setup/SponsorSuggestions.tsx` (server): section "Suggested sponsors"
  with count, linked rows, a `<details>` "Show N more" for the rest; empty → renders nothing.
- `frontend/components/setup/SuggestionRow.tsx` (client, the whole row): Approve opens the inline form
  (brand input, category select from `/api/categories`, required when empty), "Add to
  catalog", "Cancel", "Dismiss"; spinner, error text, `router.refresh()`. 44 px targets.
- `frontend/app/(console)/setup/page.tsx`: the section in its own Suspense above Sponsors.
- Tests: `frontend/components/setup/SponsorSuggestions.test.tsx` (linked first, "Radar
  campaign @getsmileprovide", source label, disclosure count) and
  `frontend/components/setup/SuggestionRow.test.tsx` (approve posts the edited brand and
  chosen category; button disabled without a category; dismiss posts; error shown).

## Checks (only what the change touches)

```
cd backend
uv run pytest tests/test_catalog_suggestions.py tests/test_catalog_suggestions_api.py tests/test_radar_graph.py tests/test_sponsors_api.py tests/test_radar.py -q
uv run ruff check app/services/catalog_suggestions.py app/api/sponsors.py app/graphs/radar.py app/models/db.py app/models/schemas.py tests/test_catalog_suggestions.py tests/test_catalog_suggestions_api.py tests/test_radar_graph.py
uv run ruff format --check <same files>
uv run pyright <same files>
cd ..
pnpm types
pnpm --dir frontend test components/setup/SponsorSuggestions.test.tsx components/setup/SuggestionRow.test.tsx lib/setup.test.ts components/setup/SetupLists.test.tsx
pnpm --dir frontend exec eslint <touched frontend files>
pnpm --dir frontend typecheck
```

## 9. Real-data check (AC 1, AC 2)

Copy to `C:\Users\Emanuel Marcu\AppData\Local\Temp\claude\s\965565420243\scratchpad\162\`:
`data/deal_os.db`, `data/imports/`, `data/cache/`. Never write the shared DB.
1. `DATA_DIR=<copy> uv run uvicorn app.main:app --port 8162` from the worktree `backend/`.
2. `POST /api/radar/scan` (org 1). Expect the step detail with about 164 imported and 1 model
   suggestion (`feetzandco`). `GET /api/sponsors/suggestions`: 15 rows with a
   `campaign_brand`.
3. Approve each linked suggestion (`POST .../approve`, category picked where NULL, brand
   fixed for the model one if it is still a handle). Then `POST /api/radar/scan` again.
4. SQL on the copy: `SELECT brand, category FROM campaigns WHERE org_id = 1` has no brand
   matching `^[a-z0-9._]+$` and no `uncategorized` among those 15 (AC 2).
   `GET /api/radar/opportunities`: Smile Provide (and the others) have `kind = competitor`
   cards with the approved competitors (AC 1).
5. UI: own frontend on port 3162 against 8162: the Setup page lists the suggestions, approve
   one with the keyboard, it moves to Sponsors; Radar after a scan shows its competitor
   cards. Stop only the processes started here.
