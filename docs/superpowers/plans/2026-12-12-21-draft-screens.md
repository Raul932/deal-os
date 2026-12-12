# #21 Script-to-Sponsors and Radar screens on mocks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/script-to-sponsors` and `/radar` show the backend's fixture data (production analysis, campaigns, opportunities) as clickable, read-only screens, visibly labelled "Mock data", fetched through the stub endpoints so Phases 3 and 4 switch them to real data without new fetch code.

**Architecture:** Each page is a server component shell (heading, `MockDataBanner`, `<Suspense>`) around an async server component that calls `await io()` and reads through `serverApi`, with `LoadError` on failure, as `CreatorList` does. Pure rules (covered slots, bar figures, word diff, grouping opportunities) live in `lib/production.ts` and `lib/radar.ts` and are unit-tested. Client islands only where there is interaction: the evidence button (reuses `EvidenceViewer`).

**Tech Stack:** Next.js 16.5 App Router (`cacheComponents: true`), React 19.3, Tailwind 4, shadcn (`base-nova`), lucide-react, openapi-fetch, Vitest 5 + jsdom + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-21-draft-screens-design.md`

## Global Constraints

- Data only from the stub endpoints, never imported into app code: `GET /api/productions/{production_id}`, `GET /api/radar/campaigns`, `GET /api/radar/opportunities`. Fixture JSON (`contracts/mocks/*.json`) is imported in tests only, as `../../contracts/mocks/x.json` (`components/OfferView.test.tsx` does this).
- Both screens show the visible text "Mock data" on screen (not in a tooltip). No Phase 3/4 action buttons (approve, reject, publish, preview, Scan now, Build counter-campaign, pitch), not even disabled.
- Money: values come from the backend; the client only sums them in cents with `toCents` / `offerTotalCents` from `lib/pricing.ts`. Do not modify `lib/pricing.ts` (CLAUDE.md: it changes only together with `backend/app/services/pricing.py`). Whole-euro display formatting lives in `lib/production.ts`.
- Covered rule (Emanuel, option A): a slot counts when `!is_internal` and `status` is one of `approved`, `published`, `reserved`, `sold`. Bar copy, verbatim: `Budget €250,000 → €60,000 covered by 3 approved slots (24%)`; singular `1 approved slot`.
- Per-request work sits under `<Suspense>` and calls `await io()` from `next/cache` before the backend call. Read `frontend/AGENTS.md` and the relevant guide in `frontend/node_modules/next/dist/docs/` before route code.
- Types from generated `lib/types.ts` (never hand-edited): `components["schemas"]["ProductionAnalysis" | "Slot" | "SceneAnalysis" | "SceneRewrite" | "Campaign" | "Opportunity" | "Exposure"]`.
- Apple HIG: every click target `min-h-11`, contrast 4.5:1, never colour alone (icons carry text). Run `/impeccable audit` on both screens after the UI is built.
- No agent code reviews (CLAUDE.md): no reviewer subagents, no `/code-review`, no whole-branch review. Verify with tests and `pnpm check:fe`.
- Commands run from `frontend/` unless stated. `gh` is not on PATH: call `& "C:\Program Files\GitHub CLI\gh.exe"` from PowerShell. Fetch before every push (Raul's pipeline commits to FE branches). Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Branch: `fe/21-draft-screens` (already created from `main`; design committed as 762c430).

## Review Focus

1. A production with `budget_eur` 0 must not show `NaN%` or `Infinity%` → test in Task 1 (`0%`, bar width 0).
2. Covered value above the budget (e.g. €300,000 on €250,000) shows the real percent in text (`120%`) but the bar never overflows its track → tests in Tasks 1 and 3.
3. An opportunity whose `campaign_id` matches no campaign must still be shown, not dropped → test in Task 2 ("Other opportunities").
4. A scene with no slots, and an unsafe scene, render without a slot list and without a value of `€0` shown as earnings → tests in Task 3.
5. A blocked brand with `exposure: null` shows its reason but no Evidence button (nothing to open) → test in Task 3.

---

### Task 1: Production rules in `lib/production.ts` (AC1, AC2)

**Files:**
- Create: `frontend/lib/production.ts`, `frontend/lib/production.test.ts`

**Interfaces:**
- Produces:
  - `type ProductionAnalysis`, `type Slot`, `type SceneAnalysis`, `type SceneRewrite` (re-exported schema types).
  - `COVERED_STATUSES: ReadonlySet<Slot["status"]>` = approved, published, reserved, sold.
  - `isCovered(slot: Slot): boolean` — `!slot.is_internal && COVERED_STATUSES.has(slot.status)`.
  - `interface BudgetFigures { budgetCents: number; coveredCents: number; slots: number; percent: number; barPercent: number }`
  - `budgetFigures(budgetEur: number, coveredValuesEur: readonly number[]): BudgetFigures` — cents via `toCents` / `offerTotalCents`; `percent` = `Math.round(covered / budget * 100)`, 0 when budget is 0; `barPercent` = `Math.min(percent, 100)`; `slots` = `coveredValuesEur.length`.
  - `formatEurWhole(cents: number): string` — `en-IE` EUR with no decimals when `cents % 100 === 0`, else two decimals (`€250,000`, `€1,234.50`).
  - `budgetSentence(f: BudgetFigures): string` — `Budget €X → €Y covered by N approved slot(s) (Z%)`.
  - `slotsByScene(slots: readonly Slot[]): Map<number, Slot[]>` — keyed by `scene_number`, order kept.
  - `type DiffToken = { text: string; changed: boolean }`
  - `diffWords(original: string, rewritten: string): DiffToken[]` — tokens of `rewritten` split on whitespace (kept as separate unchanged tokens so the text rejoins exactly); a word is `changed` when it is not part of the word-level LCS with `original`.

- [x] **Step 1: Write the failing tests** in `lib/production.test.ts` (fixture = `../../contracts/mocks/production_analysis.json`):
  - `fixture.slots.filter(isCovered).map(s => s.id)` equals `[3, 7, 8]`; an internal slot with status `approved` is not covered; `draft` and `rejected` are not covered.
  - `budgetSentence(budgetFigures(250000, [15000, 15000, 30000]))` === `"Budget €250,000 → €60,000 covered by 3 approved slots (24%)"`.
  - `budgetSentence(budgetFigures(250000, [15000]))` ends with `"covered by 1 approved slot (6%)"`.
  - `budgetFigures(0, [5000])` has `percent` 0 and `barPercent` 0.
  - `budgetFigures(250000, [300000])` has `percent` 120 and `barPercent` 100.
  - `budgetFigures(3, [1])` has `percent` 33 (rounded).
  - `formatEurWhole(123450)` === `"€1,234.50"`; `formatEurWhole(25000000)` === `"€250,000"`.
  - `slotsByScene(fixture.slots).get(1)!.map(s => s.id)` equals `[1, 2]`; `.get(5)` is `undefined`.
  - `diffWords("ANDA ia o doză din frigider.", "ANDA ia o doză rece din frigiderul portabil.")`: joined text equals the rewritten line; changed words are exactly `["rece", "frigiderul", "portabil."]`.
  - `diffWords("a b", "a b")` has no changed token; `diffWords("", "x y")` marks both changed.
- [x] **Step 2: Run `pnpm vitest run lib/production.test.ts`** — expected FAIL (module not found).
- [x] **Step 3: Implement `lib/production.ts`** with the signatures above. `diffWords`: split both on `/(\s+)/`, run a classic LCS table over the non-whitespace words, mark rewritten words outside the LCS.
- [x] **Step 4: Run `pnpm vitest run lib/production.test.ts`** — expected PASS.
- [x] **Step 5: Commit** `lib/production.ts lib/production.test.ts` — "Production rules: covered slots, budget figures, word diff (#21)".

### Task 2: Radar rules in `lib/radar.ts` (AC3)

**Files:**
- Create: `frontend/lib/radar.ts`, `frontend/lib/radar.test.ts`

**Interfaces:**
- Produces:
  - `type Campaign`, `type Opportunity` (re-exported schema types).
  - `interface CampaignGroup { campaign: Campaign; opportunities: Opportunity[] }`
  - `groupOpportunities(campaigns: readonly Campaign[], opportunities: readonly Opportunity[]): { groups: CampaignGroup[]; orphans: Opportunity[] }` — campaigns in the order given; each group's opportunities by `score` descending; opportunities whose `campaign_id` matches no campaign go to `orphans`, also by score descending.
  - `formatScore(score: number): string` — `Math.round(score * 100) + "%"` (`0.91` → `"91%"`).
  - `formatDateRange(first: string, last: string): string` — `"10 Nov – 5 Dec 2026"` (`en-GB`, day + short month, year once at the end; both years shown when they differ).
  - `BUDGET_TIER_LABEL: Record<Opportunity["budget_tier"], string>` — read the `BudgetTier` literal in `lib/types.ts`; labels are the value capitalised plus " budget" (e.g. `"High budget"`).

- [x] **Step 1: Write the failing tests** (fixtures `campaigns.json`, `opportunities.json`):
  - with both fixtures: `groups.map(g => g.campaign.brand)` equals `["Wolt", "Vodafone"]`; Wolt's opportunities are `["Glovo", "Bolt Food"]`; Vodafone's are `["Orange", "Digi"]`; `orphans` is empty.
  - opportunities given in reverse score order come back sorted by score descending.
  - an opportunity with `campaign_id: 99` lands in `orphans`.
  - `formatScore(0.91)` === `"91%"`; `formatScore(0.555)` === `"56%"`.
  - `formatDateRange("2026-11-10", "2026-12-05")` === `"10 Nov – 5 Dec 2026"`; `formatDateRange("2025-12-20", "2026-01-04")` === `"20 Dec 2025 – 4 Jan 2026"`.
  - `BUDGET_TIER_LABEL.high` === `"High budget"`.
- [x] **Step 2: Run `pnpm vitest run lib/radar.test.ts`** — expected FAIL.
- [x] **Step 3: Implement `lib/radar.ts`.** Parse the dates as UTC (`T00:00:00Z`, `timeZone: "UTC"`) so the day never shifts.
- [x] **Step 4: Run `pnpm vitest run lib/radar.test.ts`** — expected PASS.
- [x] **Step 5: Commit** — "Radar rules: group opportunities under campaigns (#21)".

### Task 3: Script-to-Sponsors screen (AC1, AC2, AC4, AC5)

**Files:**
- Create: `frontend/components/MockDataBanner.tsx`, `frontend/components/production/BudgetRecoveryBar.tsx`, `frontend/components/production/ProductionResults.tsx`, `frontend/components/production/SceneList.tsx`, `frontend/components/production/SlotCard.tsx`, `frontend/components/production/BeforeAfter.tsx`, `frontend/components/EvidenceButton.tsx`, `frontend/components/production/ProductionSkeleton.tsx`, tests `frontend/components/production/BudgetRecoveryBar.test.tsx`, `frontend/components/production/ProductionResults.test.tsx`
- Modify: `frontend/app/(console)/script-to-sponsors/page.tsx`

**Interfaces:**
- Consumes: Task 1 (`isCovered`, `budgetFigures`, `budgetSentence`, `formatEurWhole`, `slotsByScene`, `diffWords`, types); `serverApi` (`lib/api.server.ts`), `unwrap` (`lib/api.ts`), `loadErrorMessage` (`lib/creators.ts`), `LoadError`, `EvidenceViewer`, `EXPOSURE_TYPE_LABEL` (`lib/exposure.ts`).
- Produces:
  - `MockDataBanner()` — server-safe; a pill with the text "Mock data" and the line "Fixture data from the backend's stub endpoints, not live results." (`role="note"`). Task 4 reuses it.
  - `EvidenceButton({ exposure, label }: { exposure: Exposure; label: string })` — client; a `min-h-11` button "Evidence" (icon + text) that opens `EvidenceViewer` with `label`. Task 4 reuses it.
  - `BudgetRecoveryBar({ budgetEur, coveredValuesEur }: { budgetEur: number; coveredValuesEur: readonly number[] })` — sentence from `budgetSentence`, `role="progressbar"` with `aria-valuemin=0`, `aria-valuemax=100`, `aria-valuenow={barPercent}`, `aria-label="Budget covered"`, fill width `barPercent%`; `sticky top-0` with a background.
  - `ProductionResults({ productionId }: { productionId: number })` — async server component: `await io()`, then `GET /api/productions/{production_id}` with `{ params: { path: { production_id: productionId } } }`; on error `<LoadError message={loadErrorMessage(error)} />`. Renders the header (title, type, `entity_name`, cast "Name as CHARACTER"), the bar with `analysis.slots.filter(isCovered).map(s => s.value_eur)`, then `SceneList`. `internal_slots` are not rendered.
  - `SceneList({ scenes, slots })` — one `<details>` per scene in `scene_number` order, open when it has slots; `<summary>` (`min-h-11`) shows "Scene N", heading, and "N slots · €X" (sum via `offerTotalCents` + `formatEurWhole`) or "No slots". An unsafe scene shows an icon + "Unsafe scene: {safety_reason}" and no slot cards.
  - `SlotCard({ slot })` — category, integration level, character, "Narrative Fit 9/10" + reason, value (`formatEurWhole(toCents(value_eur))`), status label, `source_lines` in a `<blockquote>`, suggested brands as chips (affinity: icon + "Affinity"), blocked brands as "Blocked: {brand}" + reason + `EvidenceButton` (label "Blocked brand") only when `exposure` is set; `BeforeAfter` when `rewrite` is set.
  - `BeforeAfter({ rewrite }: { rewrite: SceneRewrite })` — heading "Before / After", three columns "Original", "Subtle", "Hero" (`md:grid-cols-3`, stacked below), each line; Subtle and Hero lines diffed against the original line at the same index (or `""` when missing) with changed tokens in `<mark>`.
  - `ProductionSkeleton()` — `aria-busy="true"`, `aria-label="Loading production"`, no numbers or names.
  - `page.tsx`: `h1` "Script-to-Sponsors", description, `<MockDataBanner />`, `<Suspense fallback={<ProductionSkeleton />}><ProductionResults productionId={DRAFT_PRODUCTION_ID} /></Suspense>` with `const DRAFT_PRODUCTION_ID = 1` and a comment that Phase 3's intake replaces it.

- [x] **Step 1: Write the failing tests.**
  `BudgetRecoveryBar.test.tsx`: `budgetEur={250000} coveredValuesEur={[15000, 15000, 30000]}` shows `"Budget €250,000 → €60,000 covered by 3 approved slots (24%)"` and a progressbar with `aria-valuenow="24"`; `coveredValuesEur={[300000]}` shows "(120%)" and `aria-valuenow="100"`.
  `ProductionResults.test.tsx` (mock `@/lib/api.server`, `next/cache`, `next/navigation` exactly as `components/CreatorList.test.tsx`; render `await ProductionResults({ productionId: 1 })`):
  - `io` is called before `GET`, and `GET` is called with `("/api/productions/{production_id}", { params: { path: { production_id: 1 } } })`.
  - shows "Weekend la mare" and the bar sentence `"…€60,000 covered by 3 approved slots (24%)"`.
  - scene 5 shows "Unsafe scene: Drunk driving: no brand placement" and no slot card inside it.
  - slot 7's Before / After shows columns "Original", "Subtle", "Hero" and a `<mark>` containing "rece".
  - the Pepsi blocked brand has an "Evidence" button; clicking it opens a dialog titled "Coca-Cola".
  - a blocked brand with `exposure: null` (fixture copy with the exposure removed) shows its reason and no "Evidence" button.
  - no element with text "music" from `internal_slots` category appears (internal slots hidden).
  - a `GET` rejecting with status 500 renders `role="alert"`.
  - the page module renders "Mock data" (render `Page()` and assert the banner text; `ProductionResults` may be stubbed with `vi.mock`).
- [x] **Step 2: Run `pnpm vitest run components/production`** — expected FAIL.
- [x] **Step 3: Implement** the components and the page as specified.
- [x] **Step 4: Run `pnpm vitest run components/production`** — expected PASS.
- [x] **Step 5: Commit** — "Script-to-Sponsors on mocks: Budget Recovery Bar, scenes, Before / After (#21)".

### Task 4: Market Radar screen (AC3, AC4, AC5)

**Files:**
- Create: `frontend/components/radar/RadarFeed.tsx`, `frontend/components/radar/CampaignCard.tsx`, `frontend/components/radar/OpportunityCard.tsx`, `frontend/components/radar/RadarSkeleton.tsx`, `frontend/components/radar/RadarFeed.test.tsx`
- Modify: `frontend/app/(console)/radar/page.tsx`

**Interfaces:**
- Consumes: Task 2 (`groupOpportunities`, `formatScore`, `formatDateRange`, `BUDGET_TIER_LABEL`, types); Task 1 (`formatEurWhole`); `toCents`; `MockDataBanner`, `EvidenceButton` (Task 3); `CreatorAvatar` (`{ name, src, size }`); `formatViews` (`lib/creators.ts`); `EXPOSURE_TYPE_LABEL`; `serverApi`, `unwrap`, `loadErrorMessage`, `LoadError`.
- Produces:
  - `RadarFeed()` — async server component: `await io()`, then `Promise.all` of `GET /api/radar/campaigns` and `GET /api/radar/opportunities`; either failing → `LoadError`. Empty campaigns and no orphans → "No campaigns found yet." Renders one `CampaignCard` per group, then an "Other opportunities" section when `orphans` is non-empty.
  - `CampaignCard({ group }: { group: CampaignGroup })` — `h2` brand, category, `formatDateRange`, creators (avatar + name, "Roster" text for `is_roster`), "{formatViews(total_views)} views", "~{formatEurWhole(toCents(est_spend_eur))} spend (estimate)", angle summary, key messages as chips, evidence posts as a list: "{creator_name} · {platform}" + `EvidenceButton` with label `EXPOSURE_TYPE_LABEL[exposure_type]`; then a "Who to pitch" list of `OpportunityCard`.
  - `OpportunityCard({ opportunity }: { opportunity: Opportunity })` — brand, "Active now" / "Not advertising now" (icon + text), `BUDGET_TIER_LABEL`, "Score {formatScore}", why now, "~{formatEurWhole(toCents(est_budget_eur))} budget (estimate)". No buttons.
  - `RadarSkeleton()` — `aria-busy="true"`, `aria-label="Loading Market Radar"`.
  - `page.tsx`: `h1` "Market Radar", description, `<MockDataBanner />`, `<Suspense fallback={<RadarSkeleton />}><RadarFeed /></Suspense>`.

- [x] **Step 1: Write the failing tests** in `RadarFeed.test.tsx` (mocks as in `CreatorList.test.tsx`; `GET` answers by path with the fixtures):
  - `io` is called before either `GET`; both paths are requested.
  - the Wolt card contains "Glovo" before "Bolt Food" (score order) and the Vodafone card contains "Orange" and "Digi" (query within each card's `article`).
  - shows "~€21,000 spend (estimate)" and "2.1M views" (use the exact output of `formatViews(2100000)` in the assertion).
  - Glovo shows "Score 91%" and "Not advertising now"; Orange shows "Active now".
  - an Evidence button on the Wolt card opens a dialog titled "Wolt".
  - opportunities `GET` rejecting with 500 renders `role="alert"` and no campaign card.
  - campaigns `[]` and opportunities `[]` render "No campaigns found yet."
  - an orphan opportunity (`campaign_id: 99`) renders under "Other opportunities".
  - no button named "Build counter-campaign" or "Scan now" exists.
  - the page renders "Mock data".
- [x] **Step 2: Run `pnpm vitest run components/radar`** — expected FAIL.
- [x] **Step 3: Implement** the components and the page.
- [x] **Step 4: Run `pnpm vitest run components/radar`** — expected PASS.
- [x] **Step 5: Commit** — "Market Radar feed on mocks (#21)".

### Task 5: Verify on the running backend and open the PR (AC1–AC6)

**Files:**
- Modify: this plan (tick steps, note any change made during execution)

- [x] **Step 1: Run `pnpm check:fe` from the repo root** — expected: lint, typecheck, tests and build all pass.
- [x] **Step 2: By hand with `pnpm dev`:** open http://localhost:3000/script-to-sponsors and http://localhost:3000/radar. Check: "Mock data" visible on both; bar reads "Budget €250,000 → €60,000 covered by 3 approved slots (24%)" and stays at the top while scrolling the scenes; scene 5 unsafe; slot 7 Before / After with highlights; Pepsi Evidence and a Wolt Evidence dialog open; stop the backend and reload: both show the Retry error, not stale data. In the browser network panel, confirm the pages' data came from `localhost:8000` paths (server-side: check the backend log lines for the three GETs).
- [x] **Step 3: Run `/impeccable audit`** on both screens; fix findings (44 px targets, contrast, colour-only signals); re-run `pnpm check:fe`; commit "Audit fixes for the draft screens (#21)".
- [x] **Step 4: Fetch and push.** `git fetch origin && git status` (Raul's pipeline may have pushed to the branch), then `git push -u origin fe/21-draft-screens`.
- [x] **Step 5: Open the PR** with `gh pr create`: title "Script-to-Sponsors and Radar screens on mocks (#21)", body "Closes #21", the acceptance criteria ticked, and a note for Raul: "Budget Recovery counts approved, published, reserved and sold slots (internal slots excluded). The fixture's `budget_recovery` counts approved only (€45,000, 18%); please use the same rule as the client when the Phase 3 backend computes it." End with the 🤖 Claude Code line. Then `gh pr checks --watch`; fix red checks on the branch; do not merge.

## Changes made during execution

- Page tests live next to the components: `components/production/Page.test.tsx` and `components/radar/Page.test.tsx` (the plan named no file).
- The campaign card's "Evidence" and "Who to pitch" labels are styled `<p>`s, so `h3` stays reserved for opportunity brands.
- The by-hand check ran on a second dev server on port 3021 (port 3000 was the #53 worktree's server), with the demo org cookie: the backend asks for `X-Org-Id` on every `/api` route, stubs included.
- `/impeccable audit` scored 18/20 (0 P0/P1). Fixed: scenes are now `h3` headings inside their summaries, slot titles `h4`, Before / After `h5`; radar category capitalised like the slot cards. Not done: a rendered 390 px pass (layout checked in code only).
