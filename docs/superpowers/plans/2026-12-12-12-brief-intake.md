# #12 Brief intake and run progress Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On `/deal-room`, a pasted brief is parsed into an editable form (brand, budget, target, exclusions, competitors from the catalog), Run streams the inbound pipeline into `RunProgress`, and the console opens `/offers/{offer_id}`.

**Architecture:** The page stays a server component and renders one client component, `BriefIntake`, which calls the browser `api` client (`X-Org-Id` from the cookie) and `streamRun` from `lib/sse.ts`. All form rules (brand matcher ported from the backend's `find_sponsor`, chips, the run request, error copy) live in `lib/brief-form.ts` and are unit-tested without React. `RunProgress` and `ChipInput` are generic and know nothing about briefs.

**Tech Stack:** Next.js 16.5 App Router (`cacheComponents: true`), React 19.3, Tailwind 4, shadcn on Base UI, lucide-react, openapi-fetch, Vitest 5 + jsdom + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-12-brief-intake-design.md`

## Global Constraints

- Generated `lib/types.ts` is never hand-edited. Types: `components["schemas"]["ParsedBrief" | "BriefRunRequest" | "Sponsor" | "RunEvent"]`.
- `competitors` in the run request is the chip list, except `null` when the catalog read failed **and** the user never edited the chips.
- The step list comes from the events in arrival order; never a hard-coded list of steps (real graph: 8 steps; stub fixture: 10).
- Budget is euros as stated in the brief; empty input = `null`. Never converted, never `0` for empty.
- Never colour alone: every step status and chip-source note has an icon or text.
- Text contrast at least 4.5:1; every click target at least 44px (Apple HIG). Invoke `apple-hig-expert:apple-hig-expert` before styling (Task 3), run `/impeccable audit` after (Task 6).
- Read the relevant guide in `frontend/node_modules/next/dist/docs/` before Next-specific code (`page.md`, `dynamic-routes.md`, `functions/use-router.md`, `functions/not-found.md`).
- No agent code reviews (CLAUDE.md): no reviewer subagents, no `/code-review`, no whole-branch review. Verify with tests and `pnpm check:fe`.
- Commands run from `frontend/` unless stated. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Parse again after editing: the form is fully replaced by the new parse (chips, source note, edited flag reset), not merged → tests in Task 1 (`formFromParse` is pure) and Task 4.
2. Adding a chip that differs only by case or spaces (`" glovo "` when `"Glovo"` is there) or a blank chip changes nothing → test in Task 1.
3. Clearing the budget sends `budget_eur: null`, not `0` or `NaN` → test in Task 4.
4. Pressing Run twice, or Parse while a run is going: only one stream starts, Parse and the form are disabled until it ends → test in Task 5.
5. A run that fails at a middle step keeps the steps received so far, shows the failing step's detail and an error above Run, and re-enables the form; the next Run starts from an empty step list → test in Task 5.

---

### Task 1: Form rules in `lib/brief-form.ts` (AC1, AC2)

**Files:**
- Create: `frontend/lib/brief-form.ts`, `frontend/lib/brief-form.test.ts`

**Interfaces:**
- Consumes: `components` from `lib/types.ts`; `ApiError`, `BackendUnreachableError` from `lib/api.ts`; `RunError` from `lib/sse.ts`; `loadErrorMessage` from `lib/creators.ts`.
- Produces:
  - `type ParsedBrief`, `type BriefRunRequest`, `type Sponsor` (aliases of the generated schemas)
  - `type AgeBand = ParsedBrief["target_age_bands"][number]`; `const AGE_BANDS: readonly AgeBand[] = ["13-17", "18-24", "25-34", "35+"]`
  - `type CompetitorSource = "catalog" | "not-in-catalog" | "catalog-unavailable"`
  - `interface BriefForm { brief: ParsedBrief; competitors: string[]; competitorSource: CompetitorSource; catalogBrand: string | null; competitorsEdited: boolean }`
  - `foldName(name: string): string`
  - `findSponsor(sponsors: readonly Sponsor[], brand: string): Sponsor | null`
  - `formFromParse(parsed: ParsedBrief, catalog: readonly Sponsor[] | null): BriefForm` (`catalog` `null` = the read failed)
  - `withBrand(form: BriefForm, brand: string, catalog: readonly Sponsor[] | null): BriefForm`
  - `withCompetitors(form: BriefForm, competitors: string[]): BriefForm` (sets `competitorsEdited: true`)
  - `addChip(list: readonly string[], raw: string): string[]`; `removeChip(list: readonly string[], value: string): string[]`
  - `countryCode(raw: string): string | null` (two letters, upper-cased, else `null`)
  - `canRun(form: BriefForm): boolean` (brand non-blank)
  - `runRequest(form: BriefForm): BriefRunRequest`
  - `briefErrorMessage(error: unknown): string`

- [x] **Step 1: Write the failing tests** in `lib/brief-form.test.ts`. Catalog fixture built in the test (not from `contracts/mocks`): `Pepsi` (variants `["PepsiCo"]`, competitors `["Coca-Cola", "Fanta"]`), `Red` and `Red Bull` (competitors `["Monster"]`), `Timișoreana` (competitors `["Ursus"]`).
  - `findSponsor`: `"pepsi"` → Pepsi; `"PEPSICO"` → Pepsi (variant); `"timisoreana"` and `"Timişoreana"` (cedilla ş) → Timișoreana; `"Red Bull Zero"` → Red Bull (longest prefix at a word boundary wins over `Red`); `"Redbull"` → `null`; `"Fanta"` → `null`; `"  "` → `null`.
  - `formFromParse(parsed /* brand "Pepsi" */, catalog)` → `competitors ["Coca-Cola","Fanta"]`, `competitorSource "catalog"`, `catalogBrand "Pepsi"`, `competitorsEdited false`, `brief` equal to `parsed`; with brand `"Glovo"` → `[]`, `"not-in-catalog"`; with `catalog null` → `[]`, `"catalog-unavailable"`; with `brand null` → `[]`, `"not-in-catalog"`.
  - `withBrand`: untouched chips are re-filled for the new brand (`"Red Bull"` → `["Monster"]`); after `withCompetitors(form, ["X"])` a brand change keeps `["X"]` and only updates `brief.brand`.
  - `addChip(["Glovo"], " glovo ")` → `["Glovo"]`; `addChip(["Glovo"], "  ")` → `["Glovo"]`; `addChip([], " Bolt Food ")` → `["Bolt Food"]`; `removeChip(["A","B"], "A")` → `["B"]`.
  - `countryCode(" ro ")` → `"RO"`; `countryCode("ROU")` and `countryCode("r1")` → `null`.
  - `runRequest`: sends the edited brief (brand, budget, bands, countries, exclusions) and chip list; `competitors null` only for `competitorSource "catalog-unavailable"` with `competitorsEdited false`; `[]` for `"not-in-catalog"`; objectives, mandatory messages, timeline and category pass through unchanged.
  - `canRun`: false for brand `null`, `""`, `"  "`; true for `"Pepsi"`.
  - `briefErrorMessage`: `new ApiError(502, { detail: "Model timed out" })` → `"Model timed out"`; `new ApiError(400, {...})` and `BackendUnreachableError` → same text as `loadErrorMessage`; `new RunError("audit failed")` → `"audit failed"`; anything else → `"Something went wrong."`.

- [x] **Step 2: Run the tests and see them fail**
  Run: `pnpm vitest run lib/brief-form.test.ts` → FAIL (module not found).

- [x] **Step 3: Implement `lib/brief-form.ts`.** `foldName` mirrors `services/orgs.py:fold`: `name.trim().normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase()`. `findSponsor` mirrors `find_sponsor` (exact match on brand or variant returns at once; else longest folded name `n` with `wanted.startsWith(n + " ")`). `briefErrorMessage`: unreachable and 400/unknown-org go to `loadErrorMessage`; other `ApiError` show the body's string `detail` when present, else `loadErrorMessage`.

- [x] **Step 4: Run the tests and see them pass**
  Run: `pnpm vitest run lib/brief-form.test.ts` → PASS.

- [x] **Step 5: Commit**
  `git add lib/brief-form.ts lib/brief-form.test.ts && git commit -m "Brief form rules: catalog matcher, chips and the run request (#12)"`

### Task 2: `RunProgress` (AC3)

**Files:**
- Modify: `frontend/lib/sse.ts`, `frontend/lib/sse.test.ts` (add `stepLabel`)
- Create: `frontend/components/RunProgress.tsx`, `frontend/components/RunProgress.test.tsx`

**Interfaces:**
- Consumes: `RunEvent` from `lib/sse.ts`.
- Produces: `stepLabel(step: string): string` in `lib/sse.ts`; `RunProgress({ steps }: { steps: readonly RunEvent[] }): JSX.Element` (client component).

- [x] **Step 1: Write the failing tests.**
  - `sse.test.ts`: `stepLabel("parse_brief")` → `"Parse brief"`; `stepLabel("audit_exposures")` → `"Audit exposures"`; `stepLabel("x")` → `"X"`.
  - `RunProgress.test.tsx`: with `[{step:"parse_brief",status:"done",detail:"Parsed Pepsi"}, {step:"expand_competitors",status:"running",detail:"…"}]` renders a list (`role="list"`) of 2 items in that order; the first item has accessible text "Parse brief" + "Done" + "Parsed Pepsi"; the second has "Running" and a spinner (`role="status"` or `aria-label="Running"`); an `error` step shows "Failed" and its detail; the list container has `aria-live="polite"`; with `steps=[]` nothing renders.

- [x] **Step 2: Run them and see them fail**
  Run: `pnpm vitest run lib/sse.test.ts components/RunProgress.test.tsx` → FAIL.

- [x] **Step 3: Implement.** `stepLabel`: replace `_` with spaces, capitalise the first letter. `RunProgress`: an `<ol>` with one row per event: lucide `Loader2` (spinning, `motion-reduce:animate-none`) / `CircleCheck` / `CircleAlert` + a visually present status word, the label, and `detail` as secondary text (error detail in `text-destructive`).

- [x] **Step 4: Run them and see them pass.** Same command → PASS.

- [x] **Step 5: Commit**
  `git commit -m "RunProgress: pipeline steps as their events arrive (#12)"` (with the four files).

### Task 3: `ChipInput` (AC2)

**Files:**
- Create: `frontend/components/ChipInput.tsx`, `frontend/components/ChipInput.test.tsx`

**Interfaces:**
- Consumes: `addChip`, `removeChip` from `lib/brief-form.ts`.
- Produces: `ChipInput(props: { label: string; values: readonly string[]; onChange: (values: string[]) => void; placeholder?: string; normalize?: (raw: string) => string | null; invalidHint?: string; disabled?: boolean }): JSX.Element` (client component).

- [x] **Step 0: Invoke `apple-hig-expert:apple-hig-expert`** and settle the look of chips, the add field and the toggle chips used in Task 4 (one style for both). Note the decisions in the commit message.

- [x] **Step 1: Write the failing tests** (user-event):
  - Typing `Bolt Food` + Enter calls `onChange([...values, "Bolt Food"])` and clears the field; a comma also adds.
  - Each chip has a remove button labelled `Remove <value>`; clicking it calls `onChange` without that value.
  - With `normalize={countryCode}`, `ROU` + Enter does not call `onChange` and shows `invalidHint`; `ro` + Enter calls `onChange([..., "RO"])`.
  - Backspace in an empty field does **not** remove a chip (no accidental deletes).
  - `disabled` disables the field and the remove buttons.

- [x] **Step 2: Run them and see them fail.** `pnpm vitest run components/ChipInput.test.tsx` → FAIL.

- [x] **Step 3: Implement `ChipInput`.** A `<fieldset>` with a `<legend>` (the label), the chips as a list, and a text input; remove buttons are at least 44px hit targets.

- [x] **Step 4: Run them and see them pass.** Same command → PASS.

- [x] **Step 5: Commit** `git commit -m "ChipInput: removable chips with an add field (#12)"`.

### Task 4: `BriefIntake`: paste, parse and edit (AC1, AC2)

**Files:**
- Create: `frontend/components/BriefIntake.tsx`, `frontend/components/BriefIntake.test.tsx`
- Modify: `frontend/app/(console)/deal-room/page.tsx`

**Interfaces:**
- Consumes: `api`, `unwrap` from `lib/api.ts`; everything from Task 1; `ChipInput` (Task 3).
- Produces: `BriefIntake(): JSX.Element` (client component, no props). Task 5 adds the run to it.

- [x] **Step 1: Write the failing tests.** Mock `@/lib/api` (`api.POST`, `api.GET` as `vi.fn`, real `unwrap`, `ApiError`, `BackendUnreachableError`) and `next/navigation` (`useRouter: () => ({ push })`). Parse resolves with `contracts/mocks/parsed_brief.json` (import it), `GET /api/sponsors` with a Pepsi catalog entry.
  - Parse is disabled with an empty textarea. Typing text and pressing Parse calls `api.POST("/api/briefs/parse", …)` with a `FormData` body whose `text` is the pasted text, and `api.GET("/api/sponsors")`.
  - The form then shows brand `Pepsi`, budget `40000`, age bands `13-17` and `18-24` pressed (`aria-pressed="true"`), `25-34` not pressed, country chip `RO`, the exclusion chip, and the catalog's competitor chips with the note "From your catalog (Pepsi)".
  - Sponsors call rejects → form still appears, competitors empty, note "Catalog unavailable: the run will use the catalog".
  - Brand not in the catalog → note "Pepsi is not in your catalog: add competitors" (with the test's brand).
  - Parse rejects with `ApiError(502, {detail: "Model timed out"})` → "Model timed out" shown in an alert (`role="alert"`), no form.
  - Clearing the budget field leaves `brief.budget_eur` `null` (assert through the run request in Task 5; here assert the field is empty and no "NaN" shows).
  - Parsing a second time replaces the form (new brand, new chips, note recomputed).

- [x] **Step 2: Run them and see them fail.** `pnpm vitest run components/BriefIntake.test.tsx` → FAIL.

- [x] **Step 3: Implement.** State: `text`, `form: BriefForm | null`, `catalog: Sponsor[] | null`, `parseError`, `parsing`. Parse runs `Promise.allSettled` on the parse call and `unwrap(api.GET("/api/sponsors"))`; a parse failure shows `briefErrorMessage`; a sponsors failure means `catalog = null`. Send the multipart body with `bodySerializer: () => formData` (openapi-fetch passes a `FormData` through and lets the browser set the boundary). Brand input calls `withBrand` on change; the competitors `ChipInput` calls `withCompetitors`; exclusions and countries write straight into `form.brief`. Budget is `<input type="number" min="0" step="any">`, empty → `null`. Age bands are four toggle buttons with `aria-pressed`. Countries use `ChipInput` with `normalize={countryCode}`, `invalidHint="Use a two-letter country code, like RO"`. The page renders `<BriefIntake />` under its heading and description.

- [x] **Step 4: Run them and see them pass.** Same command → PASS.

- [x] **Step 5: Commit** `git commit -m "Deal Room: paste a brief, parse it into an editable form (#12)"`.

### Task 5: Run, progress and the offer route (AC2, AC3, AC4, AC5)

**Files:**
- Modify: `frontend/components/BriefIntake.tsx`, `frontend/components/BriefIntake.test.tsx`, `frontend/lib/workspaces.ts`, `frontend/lib/workspaces.test.ts`
- Create: `frontend/app/(console)/offers/[id]/page.tsx`

**Interfaces:**
- Consumes: `streamRun`, `upsertStep`, `RunEvent` from `lib/sse.ts`; `runRequest`, `canRun`, `briefErrorMessage` (Task 1); `RunProgress` (Task 2).
- Produces: `activeWorkspace("/offers/…")` returns `"/deal-room"`; route `/offers/[id]` (placeholder that #13 replaces).

- [x] **Step 1: Write the failing tests.** In `BriefIntake.test.tsx`, partially mock `@/lib/sse` (`streamRun: vi.fn()`, the rest real). Replay `contracts/mocks/events_brief_run.json` through `onEvent`, then resolve with `1` (this is AC5's stub run).
  - After editing (brand → `Pepsi Max`, remove `Fanta`, add `Bolt Food`, toggle `25-34` on, clear budget), Run calls `streamRun("/api/briefs/run", { body, onEvent, signal })` with `body` equal to `runRequest(form)` of the edited values: `competitors ["Coca-Cola","Bolt Food"]`, `budget_eur null`, bands `["13-17","18-24","25-34"]`.
  - With a deferred `streamRun`: after the first `running` event one row "Parse brief" is "Running"; after its `done` it is "Done" and the next step appears; rows appear in event order (10 for the fixture).
  - On resolve with `1`, `push("/offers/1")` is called once.
  - Run is disabled when `canRun` is false (brand cleared). Double-clicking Run calls `streamRun` once; Parse, the textarea and the form are disabled while it runs.
  - `streamRun` rejects with `RunError("audit failed")` after an `audit_exposures` `error` event: that row shows "Failed" + its detail, "audit failed" is in an alert, the form is enabled again, and a second Run starts with an empty step list.
  - Unmounting during a run aborts the `signal` passed to `streamRun`.
  - `workspaces.test.ts`: `activeWorkspace("/offers/12")` → `"/deal-room"`; `activeWorkspace("/offersx")` → `null`.

- [x] **Step 2: Run them and see them fail.** `pnpm vitest run components/BriefIntake.test.tsx lib/workspaces.test.ts` → FAIL.

- [x] **Step 3: Implement.** Run state: `steps: RunEvent[]`, `running`, `runError`, an `AbortController` ref aborted on unmount (effect cleanup) and replaced per run. `onEvent` does `setSteps((s) => upsertStep(s, e))`. On result, `router.push(\`/offers/${id}\`)` and leave `running` true (the page is leaving). In `activeWorkspace`, treat `/offers` and `/offers/*` as the Deal Room. The offer page follows `app/(console)/creators/[id]/page.tsx` (params awaited inside a `<Suspense>` child; non-integer or < 1 id → `notFound()`) and renders `WorkspacePlaceholder` with title `Offer #<id>` and description "The offer view comes in #13."

- [x] **Step 4: Run them and see them pass.** Same command → PASS.

- [x] **Step 5: Commit** `git commit -m "Deal Room: run the brief with live progress, open the offer (#12)"`.

### Task 6: Verify on real data, audit, check (all ACs)

**Files:**
- Modify: whatever the audit asks for; `docs/superpowers/plans/2026-12-12-12-brief-intake.md` (ticks and changes)

- [x] **Step 1: Full check.** From the repo root: `pnpm check:fe` → lint, typecheck and tests green.
- [ ] **Step 2: Real data, end to end.** _Open: this laptop has no `GEMINI_API_KEY` and no `data/cache`, so the real parse answers 503 "GEMINI_API_KEY is not set". Verified instead: the real `POST /api/briefs/run` streams all 8 steps (audit and match run in parallel) and ends with `result_id` 1 (curl); `/sponsors` is still the stub on main (#73 open)._ `pnpm dev` from the root (backend with the `.env` LLM key). In the browser, open `/deal-room` with the demo org selected, paste a test brief from `docs/plan/prep-pack.md` → "Five test briefs" (the Pepsi one), press Parse: the form fills (AC1). Edit the budget and remove one competitor chip, press Run: steps appear one by one (AC3), backend log shows the edited values (AC2), the console lands on `/offers/<id>` (AC4). Note in the PR whether the competitor chips came from the real catalog (#73 merged) or the stub.
- [x] **Step 3: Failure path on real data.** _Done in the browser against the real backend: Parse shows "GEMINI_API_KEY is not set" in the alert._ Stop the backend and press Parse: the unreachable message shows, nothing crashes.
- [x] **Step 4: `/impeccable audit`** on `/deal-room` (form, chips, progress) and fix what it finds; run the HIG checker on the changed components. Re-run `pnpm check:fe`.
- [x] **Step 5: Tick the plan and the issue.** Tick this plan's steps and record any deviation in it; tick #12's checklist with `gh issue edit`.
- [ ] **Step 6: Commit and open the PR.** Commit the audit fixes and the plan, `git fetch` first (Raul's pipeline may have pushed to the branch), push, `gh pr create` with "Closes #12" and the acceptance criteria ticked, then `gh pr checks --watch`. Do not merge.

## Changes made during execution

- The Apple HIG skill ran in Task 2 instead of Task 3 Step 0, because `RunProgress` is the first styled component. It covers Tasks 2–4.
- `RunProgress`'s list carries `aria-label="Run progress"`. The offer placeholder reuses `parseCreatorId` for the id.
- `/impeccable audit` (18/20) found two `ChipInput` issues, both fixed with tests. A comma split free-text exclusions into chips, so the new prop `commaSeparates={false}` is set for Exclusions. Long chips overflowed, so chips now wrap (`min-h-8`, `max-w-full`).
- HIG checker: contrast and targets 100/100 on the dark theme tokens.
