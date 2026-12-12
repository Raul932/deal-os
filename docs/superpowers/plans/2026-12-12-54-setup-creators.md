# #54 Setup workspace: creators, CSV upload and the first run Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new organization adds its creators in Setup (by hand or CSV), watches them index to ready without a reload, imports sponsors from CSV, and follows a checklist to its first brief in the Deal Room.

**Architecture:** The Setup creator list becomes a client component (`SetupCreators`) seeded by a server wrapper; it holds the rows, hosts the Add creator form and the creator CSV upload, and polls `GET /api/creators` every 2 s while any row is pending or indexing (`useCreatorPolling`), refreshing the page once when the run settles. A reusable `CsvImport` client component uploads multipart to either import endpoint. `SetupChecklist` (server) derives its steps from `GET /api/orgs/{id}` plus the ready count. `DealRoomGate` (server) shows an empty state for an org with no creators. Pure rules live in `lib/setup.ts`.

**Tech Stack:** Next.js 16.5 App Router (`cacheComponents: true`), React 19.3, Tailwind 4, shadcn (`base-nova`), lucide-react, openapi-fetch, Vitest 5 + jsdom + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-54-setup-creators-design.md`

**Branch:** `fe/54-setup-creators`, cut from `origin/fe/53-setup-workspace` (PR #84, open). When #84 is merged: `git fetch && git rebase --onto origin/main origin/fe/53-setup-workspace`. Push with `git push -u origin fe/54-setup-creators` (the branch has no upstream on purpose).

## Global Constraints

- No optimistic status: a row's status is only what the backend returned (the POST/reindex response or a poll). Lists re-read with `router.refresh()` after each write.
- Per-request server work sits under `<Suspense>` and calls `await io()` (from `next/cache`) before the backend call, as `SetupCreatorList` and `CreatorList` do.
- Read `frontend/AGENTS.md` and the relevant guide in `frontend/node_modules/next/dist/docs/` before Next-specific code.
- Reuse from #53: `SetupSection`, `ROW` (`components/setup/SetupSection.tsx`), `INPUT`, `LABEL` (`components/setup/styles.ts`), `actionErrorMessage` (`lib/setup.ts`), `LoadError`, `loadErrorMessage` (`lib/creators.ts`). Backend `detail` text shows verbatim for 409/422/502/503 through `actionErrorMessage`.
- Multipart uploads follow `BriefIntake.tsx`: build a `FormData` with field `file`, then `api.POST(path, { body: { file } as never, bodySerializer: () => form })` (openapi-fetch passes the `FormData` through untouched; the cast satisfies the generated body type, which declares `file` as a string).
- Types from generated `lib/types.ts` only: `CreatorSummary`, `CreatorCreate`, `ImportCounts`, `SetupStatus`, `Entity`. Never hand-edit it.
- Do not touch files #20 changes: `CreatorCard.tsx`, `BriefIntake.tsx`, `CreatorProfileView.tsx`, offer components.
- Apple HIG: every click target `min-h-11` (44 px), contrast ≥ 4.5:1, status never by colour alone. Run `/impeccable audit` after the UI is built.
- No agent code reviews (CLAUDE.md): no reviewer subagents, no `/code-review`, no whole-branch review. Verify with tests and `pnpm check:fe`.
- Commands run from `frontend/`. `gh` is `& "C:\Program Files\GitHub CLI\gh.exe"` in PowerShell. Fetch before every push. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Out of scope: editing/deleting creators, Instagram handle and notes in the form, CSV preview or template download, indexing progress percentage.

## Review Focus

1. Polling while the tab sits for minutes: one request in flight at a time, stops when every row is ready or failed, stops on unmount → tests in Task 3.
2. Backend goes down mid-indexing: the list keeps its last rows, says it can't check after 3 failed polls, and recovers by itself when the backend is back → test in Task 3.
3. A double click on Add creator, Retry or an import sends one request (buttons disabled while pending) → tests in Tasks 2, 3, 4.
4. Picking the same CSV file twice in a row still uploads the second time (the input's value is reset after each upload) → test in Task 4.
5. A creator CSV whose rows all fail (no handles): counts show 0 added plus the error lines, the failed rows appear with Retry; nothing reads as success → tests in Tasks 1 and 4.

---

### Task 1: Pure rules in `lib/setup.ts` (AC1, AC2, AC3, AC4)

**Files:**
- Modify: `frontend/lib/setup.ts`, `frontend/lib/setup.test.ts`

**Interfaces:**
- Produces:
  - types `CreatorSummary`, `CreatorCreate`, `ImportCounts`, `SetupStatus` re-exported from `components["schemas"]`.
  - `type BelongsTo = { kind: "brand"; entityId: number } | { kind: "roster" } | { kind: "watchlist" }`
  - `belongsToOptions(entities: Entity[]): { value: string; label: string; belongsTo: BelongsTo }[]` — one per entity (`value: "brand:{id}"`, label = name), then `{ value: "roster", label: "Roster, no brand" }`, `{ value: "watchlist", label: "Watchlist" }`.
  - `defaultBelongsTo(entities: Entity[]): string` — `"brand:{first id}"`, else `"roster"`.
  - `creatorCreateBody(name: string, belongsTo: BelongsTo, youtube: string, tiktok: string): CreatorCreate | null` — trimmed; empty handles omitted; null when the name is blank or both handles are blank.
  - `isActive(c: CreatorSummary): boolean` — pending or indexing.
  - `activeCount(rows: CreatorSummary[]): number`
  - `importSummary(c: ImportCounts): string` — `"{created} added, {updated} updated, {skipped} skipped"`.
  - `type ChecklistStep = { id: "brands" | "sponsors" | "creators" | "indexed"; label: string; done: boolean; note?: string }`
  - `checklistSteps(status: SetupStatus, readyCount: number): ChecklistStep[]` and `canRunBrief(readyCount: number): boolean` (`readyCount > 0`).

- [x] **Step 1: Write the failing tests** in `lib/setup.test.ts`:
  - `creatorCreateBody("  Irina Rimes ", {kind:"brand",entityId:4}, " @irinarimes ", "")` → `{ name: "Irina Rimes", is_roster: true, entity_id: 4, youtube_handle: "@irinarimes" }` (no `tiktok_handle` key).
  - roster → `is_roster: true, entity_id: null`; watchlist → `is_roster: false` and no `entity_id`.
  - blank name → `null`; both handles `"  "` → `null`; TikTok only → body with `tiktok_handle` only.
  - `belongsToOptions([{id:4,name:"Global Records",kind:"label"}])` labels → `["Global Records","Roster, no brand","Watchlist"]`; `defaultBelongsTo([])` → `"roster"`.
  - `activeCount` over pending, indexing, ready, failed → `2`.
  - `importSummary({created:0,updated:0,skipped:3,errors:["row 2: no handle"]})` → `"0 added, 0 updated, 3 skipped"`.
  - `checklistSteps({entities_count:1,sponsors_count:0,creators_count:2,creators_indexing:1,…}, 1)` → done flags `[true,false,true,false]`, indexed step `note: "1 still indexing"`; with `creators_indexing: 0` and ready `1` → indexed done; with creators all failed (ready `0`, indexing `0`) → indexed not done.
  - `canRunBrief(0)` false, `canRunBrief(1)` true.
  - Labels: `"Add your own brands"`, `"Add sponsors"`, `"Add creators"`, `"Creators indexed"`.

- [x] **Step 2:** `pnpm vitest run lib/setup.test.ts` → FAIL (functions not exported).
- [x] **Step 3:** Implement the functions above in `lib/setup.ts`.
- [x] **Step 4:** `pnpm vitest run lib/setup.test.ts` → PASS.
- [x] **Step 5:** Commit `lib/setup.ts lib/setup.test.ts` — "Setup rules for creators, imports and the checklist (#54)".

### Task 2: Creator rows and the Add creator form (AC1)

**Files:**
- Create: `frontend/components/setup/SetupCreators.tsx`, `frontend/components/setup/CreatorStatus.tsx`, `frontend/components/setup/AddCreatorForm.tsx`, tests `SetupCreators.test.tsx`, `AddCreatorForm.test.tsx`
- Modify: `frontend/components/setup/SetupCreatorList.tsx` (server wrapper: fetch creators and entities, render `SetupCreators`), `frontend/components/setup/SetupLists.test.tsx` if it asserts the old read-only rows

**Interfaces:**
- Consumes: Task 1 (`belongsToOptions`, `defaultBelongsTo`, `creatorCreateBody`).
- Produces:
  - `SetupCreators({ initial, entities }: { initial: CreatorSummary[]; entities: Entity[] })` (client) — holds `rows` state; resets to `initial` when the prop changes; renders `SetupSection` titled "Creators" with `before` = add form (and, after Task 4, the CSV import).
  - `AddCreatorForm({ entities, onAdded }: { entities: Entity[]; onAdded: (c: CreatorSummary) => void })`.
  - `CreatorStatus({ creator, onRetry, retrying, retryError }: { creator: CreatorSummary; onRetry: () => void; retrying: boolean; retryError: string | null })` — status label + icon in an `aria-live="polite"` span; Retry button only when failed.

- [x] **Step 1: Write failing tests** (mock `@/lib/api` and `next/navigation` as `AddBrandForm.test.tsx` does):
  - AddCreatorForm: fields labelled "Name", "Belongs to", "YouTube handle", "TikTok handle"; "Add creator" disabled until name + one handle; submit posts `"/api/creators"` with `{ body: { name: "Irina Rimes", is_roster: true, entity_id: 4, youtube_handle: "@irinarimes" } }`; on 201 calls `onAdded` with the returned row, clears name and handles, keeps Belongs to, calls `refresh`; button reads "Adding…" and is disabled while pending (second click sends nothing); a 422 `{detail:"No YouTube channel has the handle @nope"}` shows that text in `role="alert"` and keeps the fields.
  - SetupCreators: a row added through `onAdded` shows at once with "Waiting"; rows show "Roster · Global Records" / "Roster" / "Watchlist" and the set handles; status texts: pending "Waiting", indexing "Indexing…", ready "Ready", failed "Failed" + `index_error` text (or "Indexing failed." when null) + a "Retry" button; non-failed rows have no Retry.
- [x] **Step 2:** `pnpm vitest run components/setup` → new tests FAIL.
- [x] **Step 3:** Implement the three components and the server wrapper (both `GET /api/creators` and `GET /api/entities` via `serverApi` with `Promise.all`; `LoadError` on failure). Empty text: "No creators yet. Add one above or import a CSV." Retry wiring comes in Task 3: pass a no-op until then.
- [x] **Step 4:** `pnpm vitest run components/setup` → PASS.
- [x] **Step 5:** Commit — "Add creator form and creator status rows in Setup (#54)".

### Task 3: Live status polling and Retry (AC2)

**Files:**
- Create: `frontend/lib/use-creator-polling.ts`, `frontend/lib/use-creator-polling.test.tsx`
- Modify: `frontend/components/setup/SetupCreators.tsx`, `SetupCreators.test.tsx`

**Interfaces:**
- Consumes: Task 1 `activeCount`; Task 2 `SetupCreators`, `CreatorStatus`.
- Produces: `useCreatorPolling(rows: CreatorSummary[], setRows: (r: CreatorSummary[]) => void, opts?: { intervalMs?: number; onSettled?: () => void }): { unreachable: boolean }` — `POLL_INTERVAL_MS = 2000`, `FAILURES_BEFORE_NOTICE = 3` exported constants.

- [x] **Step 1: Write failing tests** (`vi.useFakeTimers()`, `api.GET` mocked):
  - With one pending row: after 2000 ms `GET "/api/creators"` is called once; its rows replace the list (status text changes to "Indexing…", then "Ready" on the next tick) with no reload.
  - Once every row is ready or failed, no further GET after another 10 s, and `refresh` was called exactly once.
  - With only ready rows from the start: no GET at all.
  - No overlap: a GET that has not resolved after 6 s of timers → still one call.
  - Unmount stops polling (no GET after unmount).
  - 3 rejected GETs (`BackendUnreachableError`) → "Can't check the indexing status. Retrying…" visible, rows unchanged; next successful GET hides it.
  - Retry on a failed row posts `"/api/creators/{creator_id}/reindex"` with `{ params: { path: { creator_id: 7 } } }`, the returned pending row replaces it ("Waiting"), polling resumes; Retry is disabled while the call runs; a 409 `{detail:"X is already indexing"}` shows under that row.
- [x] **Step 2:** Run `pnpm vitest run lib/use-creator-polling.test.tsx components/setup/SetupCreators.test.tsx` → FAIL.
- [x] **Step 3:** Implement the hook with a `setTimeout` chain (schedule the next poll only after the current one settles, so requests never overlap), keyed on `activeCount(rows) > 0`; call `onSettled` when a poll result has zero active rows after the previous rows had some. Wire it and Retry into `SetupCreators` (`onSettled` = `router.refresh`).
- [x] **Step 4:** Same command → PASS.
- [x] **Step 5:** Commit — "Poll creator index status and retry failed creators (#54)".

### Task 4: CSV import for creators and sponsors (AC3)

**Files:**
- Create: `frontend/components/setup/CsvImport.tsx`, `CsvImport.test.tsx`
- Modify: `frontend/components/setup/SetupCreators.tsx` (add to `before`), `frontend/components/setup/SponsorList.tsx` (add next to `AddSponsor` in `before`)

**Interfaces:**
- Consumes: Task 1 `importSummary`; `actionErrorMessage`.
- Produces: `CsvImport({ path, label, columns }: { path: "/api/creators/import" | "/api/sponsors/import"; label: string; columns: string })`.
  - Creators: `label="Import creators from CSV"`, `columns="name, agency, is_roster, youtube_channel_id, youtube_handle, tiktok_handle, instagram_handle, notes"`.
  - Sponsors: `label="Import sponsors from CSV"`, `columns="brand, category, competitors, adjacent_categories, cooldown_days, budget_tier, age_restriction, is_ecosystem_partner, notes"`.

- [x] **Step 1: Write failing tests:**
  - Choosing `new File(["name,…\nINNA,…"], "creators.csv", {type:"text/csv"})` via `userEvent.upload` posts to the given path; the serialized body is a `FormData` whose `file` is that file (assert as `BriefIntake.test.tsx` does with `bodySerializer()`).
  - Response `{created:2,updated:1,skipped:0,errors:[]}` → "2 added, 1 updated, 0 skipped" in `role="status"`; `refresh` called.
  - Response with `errors: ["Row 3: unknown category bikes"]` → that line listed under the counts.
  - 422 `{detail:"Missing columns: brand"}` → that text in `role="alert"`, no counts.
  - Empty file (size 0) → "The file is empty." and no POST.
  - Button shows "Importing…" and is disabled while pending.
  - Uploading the same file a second time after a result triggers a second POST (input value reset).
- [x] **Step 2:** `pnpm vitest run components/setup/CsvImport.test.tsx` → FAIL.
- [x] **Step 3:** Implement: a visually hidden `<input type="file" accept=".csv,text/csv">` driven by a `Button` (`min-h-11`, Upload icon) with the label; columns hint as `text-sm text-muted-foreground` under it; place it in both sections.
- [x] **Step 4:** `pnpm vitest run components/setup` → PASS.
- [x] **Step 5:** Commit — "CSV import for creators and sponsors in Setup (#54)".

### Task 5: Setup checklist (AC4)

**Files:**
- Create: `frontend/components/setup/SetupChecklist.tsx` (server loader + `ChecklistView` presentational export), `SetupChecklist.test.tsx`
- Modify: `frontend/app/(console)/setup/page.tsx` (checklist first, in its own `<Suspense>` with a skeleton)

**Interfaces:**
- Consumes: Task 1 `checklistSteps`, `canRunBrief`; `getServerOrgId()` from `lib/org.server.ts`.
- Produces: `SetupChecklist()` (async server) and `ChecklistView({ steps, canRun }: { steps: ChecklistStep[]; canRun: boolean })`.

- [x] **Step 1: Write failing tests** for `ChecklistView`: heading "Get set up" with "2 of 4 done"; each step a list item with its label and done state announced (`aria-label` or visually hidden "Done"/"To do", not colour alone); the indexed step's note shown; "Run your first brief" is a link to `/deal-room` in both states, primary style when `canRun`, otherwise secondary with "Works once a creator is ready".
- [x] **Step 2:** `pnpm vitest run components/setup/SetupChecklist.test.tsx` → FAIL.
- [x] **Step 3:** Implement. Loader: `await io()`, org id from the cookie, `Promise.all([serverApi.GET("/api/orgs/{org_id}", { params: { path: { org_id: Number(id) } } }), serverApi.GET("/api/creators")])`, ready count = rows with `index_status === "ready"`; `LoadError` on failure.
- [x] **Step 4:** `pnpm vitest run components/setup` → PASS.
- [x] **Step 5:** Commit — "Setup checklist that leads to the first brief (#54)".

### Task 6: Empty states in Deal Room and Creators (AC5)

**Files:**
- Create: `frontend/components/SetupEmptyState.tsx`, `frontend/components/DealRoomGate.tsx`, `DealRoomGate.test.tsx`
- Modify: `frontend/app/(console)/deal-room/page.tsx` (wrap `<BriefIntake />` in `<Suspense><DealRoomGate>…</DealRoomGate></Suspense>`), `frontend/components/CreatorList.tsx` (use `SetupEmptyState`), `frontend/components/CreatorList.test.tsx`

**Interfaces:**
- Produces: `SetupEmptyState({ title, body }: { title: string; body: string })` — dashed box as `CreatorList`'s today, plus a link button "Open Setup" to `/setup` (`min-h-11`). `DealRoomGate({ children }: { children: ReactNode })` (async server).

- [x] **Step 1: Write failing tests:** `DealRoomGate` with `GET /api/creators` → `[]` renders "No creators yet", "Add your roster in Setup to run a brief against it." and a link "Open Setup" with `href="/setup"`, and not the children; with one creator renders the children; with an `ApiError` renders `LoadError`. `CreatorList` with `[]` shows the "Open Setup" link to `/setup`.
- [x] **Step 2:** `pnpm vitest run components/DealRoomGate.test.tsx components/CreatorList.test.tsx` → FAIL.
- [x] **Step 3:** Implement (gate: `await io()`, `serverApi.GET("/api/creators")`).
- [x] **Step 4:** Same command → PASS.
- [x] **Step 5:** Commit — "Deal Room and Creators empty states point to Setup (#54)".

### Task 7: Verify on real data, audit, PR (AC1–AC6)

- [x] **Step 1:** `pnpm check:fe` (from the repo root) → all green.
- [x] **Step 2:** `pnpm dev`; in a new organization: add a creator with a real YouTube handle and watch pending → indexing → ready without a reload (AC1, AC2); add one with a bad handle (422 message); import a CSV with a handle-less row (failed row with reason, Retry works) and `backend/seed/brands.csv` for sponsors (counts) plus a broken CSV (error) (AC3); checklist ticks and "Run your first brief" opens `/deal-room` (AC4); a fresh org shows the empty states on Deal Room and Creators (AC5). Note each result for the PR.
- [x] **Step 3:** `/impeccable audit` on Setup, Deal Room and Creators; fix findings; rerun `pnpm check:fe`; commit.
- [x] **Step 4:** Tick the issue's checklist and acceptance criteria; tick this plan's steps and note any change made during execution; commit the plan.
- [x] **Step 5:** `git fetch`, then push `-u origin fe/54-setup-creators`. Open the PR with "Closes #54", noting it builds on #84, the real-data results, and the AC ticked. `gh pr checks --watch`; fix red checks; do not merge.

## Changes made during execution

- Task 2: the Retry error renders in the `SetupCreators` row, not through a `CreatorStatus` `retryError` prop.
- Task 3: only the row being retried shows "Retrying…"; a second Retry anywhere is ignored while one runs.
- Task 5: the checklist's JSX moved out of the `try` block (React lint rule).
- Task 7 (real data): handles are keyed by platform; the same handle on YouTube and TikTok (INNA) clashed as React keys. Test added.
- Task 7 (audit, 18/20): a hint "Give a YouTube or TikTok handle, or both." under the handle fields, tied to them with `aria-describedby`. Deferred P3s: one live region per row; the Deal Room skeleton is list-shaped.
- Task 7: no `YOUTUBE_API_KEY` on this laptop, so adding by YouTube handle answered 503 (shown under the form, fields kept) and cached creators indexed faster than the 2 s refresh. The live poll was seen on real data through Retry (reindex → poll → failed → one refresh); the slow pending → indexing → ready path is covered by fake-timer tests and needs a look on a laptop with the key.
- An uncommitted rewrite of the spec appeared mid-run (page refresh instead of list polling); Emanuel chose to keep the committed design.
