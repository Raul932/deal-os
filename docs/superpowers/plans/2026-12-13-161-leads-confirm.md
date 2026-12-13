# #161 Radar R4: unconfirmed leads a rep can act on (plan)

Spec: `docs/superpowers/specs/2026-12-13-161-leads-confirm-design.md`.
Worktree `C:\Users\Emanuel Marcu\Documents\Github\deal-os-161`, branch `fe/161-leads-confirm`
(based on PR #186). Tests first for each step (`superpowers:test-driven-development`).

## Acceptance criteria

- **AC 1**: Confirming a real lead makes a campaign after the next scan.
- **AC 2**: Dismissing a lead hides it after a reload.
- **AC 3**: Alina Ceușan's @tasihomestudio stories show as one series row.
- **AC 4** (issue "What to build"): Lead handles map to catalog brands through the `handles`
  in the contacts file.

## Steps

1. **Dismissal table** (AC 2). `backend/app/models/db.py`: add `lead_dismissals` to
   `SCHEMA`. Test: `tests/test_radar_leads.py::test_dismissal_table_exists` (create_tables
   on a fresh DB, insert a row, check the unique key).
   `cd backend && uv run pytest tests/test_radar_leads.py -q -k dismissal_table`

2. **Brand resolver** (AC 4). `backend/app/services/radar_leads.py`: `LeadBrand` and
   `lead_brand()` (catalog by handle, then contact handle to catalog brand, then the contact
   name, then the handle). `list_leads` groups and displays with it. Tests in
   `tests/test_radar_leads.py`:
   - `test_contact_handle_maps_to_catalog_brand`: contact "Dr. Max" with handle
     `drmaxfarmacie`, catalog "Dr. Max" (health) -> lead brand "Dr. Max", category health.
   - `test_contact_handle_without_catalog_shows_contact_name`: "Tasi Home Studio", None.
   - `test_two_handles_of_one_brand_are_one_lead`: `fratelli_bucharest` and `fratelligrup`.
   - The existing tests stay green (`@handle` without a contact, catalog names win).
   `uv run pytest tests/test_radar_leads.py -q`

3. **Story series** (AC 3). `schemas.py`: `LeadEvidence.content_item_ids: list[int]`,
   `last_posted_at: datetime | None = None`. `list_leads`: stories of one creator, one brand
   and one local day form one row. Tests:
   - `test_story_series_is_one_row`: 4 stories on one day -> 1 row, 4 ids, first URL,
     `last_posted_at` = the last story's time.
   - `test_stories_on_two_days_or_by_two_creators_are_two_rows`.
   - `test_posts_are_never_a_series`: 2 posts on one day -> 2 rows, one id each.
   `uv run pytest tests/test_radar_leads.py -q`

4. **Confirm and dismiss services** (AC 1, AC 2). `radar_leads.py`:
   `confirm_leads(conn, org_id, ids, note)` and `dismiss_leads(conn, org_id, ids)`. Both
   check that every id is a current lead of the org (raise `LeadNotFoundError`, write
   nothing), then commit. `LEADS_SQL` adds `NOT EXISTS` on `lead_dismissals`. Tests:
   - `test_confirm_writes_a_rep_paid_row`: brand, category (`uncategorized` when unknown),
     `detector 'rep'`, `matched_text` = note, the default text without a note, screenshot
     path, `in_catalog`.
   - `test_confirm_twice_keeps_one_row`.
   - `test_confirmed_lead_leaves_the_list_and_clusters`: after confirm, `list_leads` is
     empty; `load_paid_posts` + `cluster_campaigns` give one cluster for the brand.
   - `test_confirmed_lead_survives_layer1_rerun`: `_prune` for `layer1_text` keeps the row.
   - `test_dismissed_lead_is_hidden_and_survives_reimport`: dismiss, then upsert the item
     again with `ad_decision 'suspected'` -> still hidden.
   - `test_unknown_or_other_org_ids_write_nothing`: roster item, other org's item, already
     confirmed item.
   `uv run pytest tests/test_radar_leads.py -q`

5. **Scan end to end** (AC 1). `tests/test_radar_graph.py::test_confirmed_lead_makes_a_campaign`:
   seed one suspected story of an outside creator, `confirm_leads`, `run_scan(...,
   FakeClient([ANSWER]))` -> `counts.campaigns == 1`, and the campaign's evidence has the
   `rep` row with the note.
   `uv run pytest tests/test_radar_graph.py -q -k confirmed_lead`

6. **Routes** (AC 1, AC 2). `backend/app/api/radar.py`: `POST /api/radar/leads/confirm`
   (`LeadConfirmRequest`), `POST /api/radar/leads/dismiss` (`LeadDismissRequest`), both 204,
   404 on `LeadNotFoundError`, 422 on an empty or oversize list. Tests in
   `tests/test_radar_leads.py`: confirm/dismiss via `TestClient`, org header required,
   another org's id is 404. Add both paths to `test_radar_routes_require_org_header` in
   `tests/test_radar_api.py`.
   `uv run pytest tests/test_radar_leads.py tests/test_radar_api.py -q`
   Then, on the touched files:
   `uv run ruff check app/models/db.py app/models/schemas.py app/services/radar_leads.py app/api/radar.py tests/test_radar_leads.py tests/test_radar_graph.py tests/test_radar_api.py`,
   `uv run ruff format --check` on the same files, `uv run pyright` on the same files.

7. **Contract** (AC 1-3). From the worktree root: `pnpm types`. Update
   `contracts/mocks/radar_leads.json` (add `content_item_ids`, make the two mock stories one
   series row with `last_posted_at`). Commit `contracts/openapi.json` and
   `frontend/lib/types.ts`.

8. **Series row in LeadCard** (AC 3). `frontend/components/radar/LeadCard.tsx`; a
   `formatTimeRange` helper in `frontend/lib/radar.ts` (local time). Test
   `frontend/components/radar/LeadCard.test.tsx`: a series row says "Story series ·
   4 stories" and "23:02–23:31", with one "Open first story" link; a post row is unchanged.
   `pnpm --dir frontend test components/radar/LeadCard.test.tsx lib/radar.test.ts`

9. **LeadActions** (AC 1, AC 2). New `frontend/components/radar/LeadActions.tsx` (like
   `ProspectActions`), placed in `LeadCard`. Test `LeadActions.test.tsx`: Confirm opens the
   dialog, sends every id and the note, refreshes; Dismiss sends every id and refreshes; a
   double click sends once; a 404 shows the error; buttons are at least `min-h-11` and named
   with the brand. `RadarFeed.test.tsx` stays green with the new mock.
   `pnpm --dir frontend test components/radar/LeadActions.test.tsx components/radar/LeadCard.test.tsx components/radar/RadarFeed.test.tsx`
   `pnpm --dir frontend exec eslint components/radar/LeadActions.tsx components/radar/LeadCard.tsx lib/radar.ts`
   `pnpm --dir frontend typecheck`
   UI rules: `apple-hig-expert` while building, `/impeccable audit` on the card after.

10. **Real-data check** (AC 1-4). Never write `data/deal_os.db`.
    - Copy `data/deal_os.db`, `data/imports/`, `data/media/frames/` and `data/cache/` to
      `C:\Users\Emanuel Marcu\AppData\Local\Temp\claude\s\965565420243\scratchpad\161\`.
    - From `backend/`: `DATA_DIR=<scratch>/161 uv run uvicorn app.main:app --port 8161`.
      From `frontend/`: `NEXT_PUBLIC_API_URL=http://localhost:8161 pnpm dev --port 3161`.
    - AC 3, AC 4: `GET :8161/api/radar/leads` has the lead "Tasi Home Studio" with one
      evidence row of 4 `content_item_ids` (627, 629, 632, 634). The Radar page on :3161
      shows "Story series · 4 stories".
    - AC 1: in the UI, Confirm "Tasi Home Studio" with a note; the lead leaves the list;
      press Scan (a live LLM call for the new summary, cached under the scratch cache);
      `GET :8161/api/radar/campaigns` has a "Tasi Home Studio" campaign with the 4 `rep`
      rows; the feed shows its card.
    - AC 2: Dismiss "Metapic"; reload; it is gone and the other leads stay.
    - Screenshots of each state for the PR. Stop only the two processes started here.

11. **Issue and PR.** Tick the issue's boxes with `gh issue edit 161`, link the spec and the
    plan in it, push `fe/161-leads-confirm`, open a PR to `main` with "Closes #161", the
    evidence per AC, the checks run and a note that the branch is based on PR #186.
