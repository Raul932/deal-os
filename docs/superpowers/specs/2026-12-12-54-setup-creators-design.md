# #54 Setup workspace: creators, CSV upload and the first run: design

**Issue:** #54 (frontend lane, S3, H7–H8). **Approved:** 2026-12-12 by Emanuel (approach 1,
live status by polling the creator list; "Belongs to" select).
**Branch:** `fe/54-setup-creators`, cut from `fe/53-setup-workspace` (PR #84, open). Once
#84 is merged: `git rebase --onto origin/main origin/fe/53-setup-workspace`.

## Intent

Second half of Gate S3 (#55, AC-14): a new organization created in the console gets its
creators by hand or from a CSV, watches them index to ready on screen, and is led to its
first brief run. #53 gave Setup its brands and sponsors; this adds the creators, the CSV
upload, the checklist and the empty states that send a new organization to Setup.

## Acceptance criteria (from the issue)

- AC1: The Add creator form takes a name, an own brand or watchlist, and YouTube and TikTok
  handles; the new row shows at once with status pending.
- AC2: The status on the row changes on screen, without a reload, through indexing to
  ready; a failed row shows the reason and a Retry button that calls reindex.
- AC3: A CSV with the seed columns can be uploaded for creators and for sponsors and shows
  the counts imported; a bad file shows an error.
- AC4: The setup checklist ticks its steps from the real counts and ends with "Run your
  first brief", which opens the Deal Room.
- AC5: For a new organization the empty Deal Room and Creators workspaces show an empty
  state that links to Setup.
- AC6: `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: add creator form, live index status with Retry, CSV upload for creators and
  sponsors, setup checklist, Deal Room and Creators empty states linking to Setup, tests.
- Non-goals: editing or deleting a creator (no endpoint), Instagram handle and notes in the
  form (the backend accepts them; not in the AC), a progress percentage for indexing (the
  backend has none), a CSV preview before upload, a downloadable CSV template.
- Anti-goals: a row shown as ready before the backend says so (no optimistic status). A
  poll that runs forever or keeps running after everything is ready or failed. A failed
  import that looks like a success. Mock data shown as an organization's data.

## Constraints (what the code says today)

- **Backend is done on main** (#51, #52): `POST /api/creators` (`CreatorCreate`: name,
  is_roster, entity_id, youtube_handle, tiktok_handle, …) → 201 `CreatorSummary` with
  `index_status = pending`, then indexes in a background task. Errors: 409 "X already
  exists", 422 "Give a YouTube or TikTok handle", 422 "No YouTube channel has the handle
  @x", 422 "Unknown own brand", 502/503 from YouTube. The handle is resolved before the
  answer, so the call can take a second or two.
- `GET /api/creators` → `CreatorSummary[]` with `index_status` (pending, indexing, ready,
  failed) and `index_error`. Nothing pushes changes: polling is the only way to see them.
- `POST /api/creators/{id}/reindex` → `CreatorSummary` (pending); 409 "X is already
  indexing", 404.
- `POST /api/creators/import` and `POST /api/sponsors/import`: multipart field `file` →
  `ImportCounts` (`created`, `updated`, `skipped`, `errors: string[]`); 422 with a `detail`
  for a file it cannot read (wrong columns, not CSV). Creator import queues the touched
  rows for indexing in the background; a row without a handle is set `failed`. Sponsor
  import reruns Layer 1 before answering, so it can take a few seconds.
- `GET /api/orgs/{id}` (id must equal `X-Org-Id`) → `SetupStatus`: `entities_count`,
  `creators_count`, `sponsors_count`, `creators_indexing` (pending + indexing). It has no
  ready count.
- Seed columns: creators `name,agency,is_roster,youtube_channel_id,youtube_handle,
  tiktok_handle,instagram_handle,notes`; sponsors `brand,category,competitors,
  adjacent_categories,cooldown_days,budget_tier,age_restriction,is_ecosystem_partner,notes`.
- Multipart through openapi-fetch: pass `FormData` with `bodySerializer: () => body`, as
  `BriefIntake` does.
- #53 patterns to reuse: `SetupSection`, `ROW`, `INPUT`, `LABEL`, `actionErrorMessage`,
  `LoadError`, server lists behind `await io()` and `<Suspense>`, client forms that call
  `router.refresh()` after a write. Next.js 16 with `cacheComponents`; read
  `frontend/AGENTS.md` before route code.
- #20 (in progress in its own worktree) changes `CreatorCard`, `BriefIntake` and offer
  files. This work stays out of those files: the Deal Room empty state lives in the page,
  the Creators empty state in `CreatorList`.
- UI rules: Apple HIG sizes (44 px targets), `/impeccable audit` after the UI change.

## Approaches

1. **Poll only the creator list (chosen).** The Setup creator list becomes a client
   component that starts from the server's rows and polls `GET /api/creators` every 2 s
   while any row is pending or indexing; it stops when none is. When a poll sees the last
   active row settle it calls `router.refresh()` once, so the checklist re-reads its
   counts. Cheap, and only that list re-renders.
2. `router.refresh()` on a timer. Simpler, but re-renders every list and the checklist
   every 2 s on the server and can disturb a sponsor draft being edited.
3. Poll `GET /api/orgs/{id}` and refresh when `creators_indexing` changes. Two steps and
   still a full re-render; its only gain is a smaller response.

Emanuel picked 1.

## Design

### Creators section on Setup (AC1, AC2)

- `SetupCreatorList` (server) reads `GET /api/creators` and `GET /api/entities` and renders
  `SetupCreators` (client) with both. Load errors show `LoadError`, as today.
- `SetupCreators` keeps the rows in state, seeded from the server's rows and replaced
  whenever the server sends new ones (after a `router.refresh()`). Section heading and
  count as in `SetupSection`; above the rows: the Add creator form and the creator CSV
  upload.
- **Row:** name; under it "Roster · {own brand}" or "Roster" or "Watchlist", and the
  handles (YouTube, TikTok) that are set; on the right the status:
  - pending: "Waiting" with a muted dot;
  - indexing: "Indexing…" with a spinner (`aria-hidden`), the text carries the meaning;
  - ready: "Ready" with a check;
  - failed: "Failed" in the destructive colour, the `index_error` text under the row (or
    "Indexing failed." when it is empty), and a Retry button (44 px).
  The status text sits in a `role="status"` / `aria-live="polite"` region per row, so a
  screen reader hears the change.
- **Add creator form** (client): Name (text), Belongs to (select), YouTube handle, TikTok
  handle, Add creator.
  - Belongs to: one option per own brand ("{name}" → `is_roster: true, entity_id`),
    "Roster, no brand" (`is_roster: true, entity_id: null`), "Watchlist" (`is_roster:
    false`). Default: the first own brand if there is one, else "Roster, no brand".
  - Handles are sent trimmed; an empty one is omitted. Add is disabled until the name and
    at least one handle are filled (the backend's own rule, checked early).
  - Pending state "Adding…" (the backend resolves the handle before answering). On 201 the
    returned row is added to the list at once with its pending status, the form clears
    (Belongs to keeps its value), polling starts, and `router.refresh()` updates the
    checklist. Errors: `actionErrorMessage` under the form; the fields keep their text.
- **Polling** (hook `useCreatorPolling`): while any row is pending or indexing, every 2 s
  `GET /api/creators` through the client `api` replaces the rows. One request at a time
  (no overlap), stops on unmount and when no row is active, and refreshes the page once
  when the active count drops to zero. A failed poll keeps the last rows and tries again
  on the next tick; after 3 failures in a row it shows "Can't check the indexing status.
  Retrying…" above the list until a poll succeeds. The pure rules (is any row active, did
  the run just settle) live in `lib/setup.ts` and are unit-tested.
- **Retry:** `POST /api/creators/{id}/reindex` → the returned row replaces the old one
  (pending) and polling restarts. 409 or other errors show under that row.

### CSV upload (AC3)

- `CsvImport` (client), used twice: in the Creators section (`/api/creators/import`, label
  "Import creators from CSV") and in the Sponsors section (`/api/sponsors/import`, label
  "Import sponsors from CSV"), each with one line naming the seed columns it expects.
- A button opens the file picker (`accept=".csv,text/csv"`); choosing a file uploads it at
  once as multipart `file`. Pending state "Importing…" (sponsor import reruns Layer 1).
- Result line: "{created} added, {updated} updated, {skipped} skipped" (zero parts kept, so
  the user sees the whole count), then each entry of `errors` as a list under it. 422 or
  any error: `actionErrorMessage` in the destructive colour, no counts. A file the browser
  reports as empty is refused before upload with "The file is empty."
- After a success: `router.refresh()`. Creator rows come back pending, and the creator
  list's polling picks them up.

### Setup checklist (AC4)

- `SetupChecklist` (server, top of the Setup page, own `<Suspense>`) reads
  `GET /api/orgs/{orgId}` (org ID from the cookie) and `GET /api/creators` for the ready
  count (SetupStatus has none). The step rules are a pure function in `lib/setup.ts`:
  1. Add your own brands: `entities_count > 0`
  2. Add sponsors: `sponsors_count > 0`
  3. Add creators: `creators_count > 0`
  4. Creators indexed: at least one creator ready and `creators_indexing == 0`; while some
     index, the step shows "{n} still indexing".
  5. Run your first brief: a link to `/deal-room`, shown as the primary button once at
     least one creator is ready, as a secondary button before that with the line "Works
     once a creator is ready". Steps 1–2 do not block it (a brief can run without them);
     they stay unticked as a reminder.
- Each step shows a tick or an empty circle and its label; the done count ("3 of 4 done")
  is in the heading. It refreshes with the page (after an add, an import, or the end of an
  indexing run).

### Empty states (AC5)

- **Deal Room:** the page wraps `BriefIntake` in a server component `DealRoomGate` (own
  `<Suspense>`, `await io()`): it reads `GET /api/creators`; with zero creators it shows the
  empty state "No creators yet" / "Add your roster in Setup to run a brief against it." with
  a link button "Open Setup" (`/setup`), in place of the intake. With creators, the intake
  as today. A load error shows `LoadError`. `BriefIntake` itself is not touched.
- **Creators:** the existing empty state in `CreatorList` gets the same "Open Setup" link.

## Testing

- Unit (`lib/setup.test.ts`): Belongs to option → `CreatorCreate` body (each of the three
  kinds, handle trimming, empty handles omitted, add disabled without a handle); active-row
  and settled rules; checklist steps from counts and ready count; import result line.
- Components (Testing Library, client `api` mocked as in #53's tests): add creator (row
  appears pending at once, error path keeps fields); `SetupCreators` polling with fake
  timers (polls while active, replaces rows, stops when all are ready or failed, refreshes
  once, no overlapping requests); failed row shows the reason and Retry calls reindex;
  `CsvImport` (sends `FormData` with `file`, shows counts and row errors, 422 shows the
  message); checklist rendering; Deal Room gate and Creators empty state link to `/setup`.
- Real data, by hand, recorded in the PR: in a new org add a creator with a real YouTube
  handle and watch it go pending → indexing → ready without a reload; add one with a bad
  handle (422 message) and import a CSV row whose handle fails (failed row, Retry); import
  `backend/seed/brands.csv` and a broken CSV; follow the checklist to the Deal Room.
- `pnpm check:fe`, then `/impeccable audit` on the changed screens.

## Left to the builder

- Component and file names beyond those above, icons, skeleton shapes, exact copy of the
  column hint lines.
- Whether the checklist and the creator list share one `GET /api/creators` per request.
- Builder's call (marked): the 2 s interval and the 3-failure threshold.
