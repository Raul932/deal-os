# #29 Script results, slot review and Publish to Vault Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On `/script-to-sponsors/[id]` you can approve, reject and re-price each slot (saved through `PATCH /api/slots/{id}`). The Budget Recovery Bar follows every change. Publish to Vault asks for confirmation and publishes the approved slots, and `/vault` lists the published slots.

**Architecture:** Pure rules live in `lib/slot-review.ts`. There are two client components: `SlotActions`, which goes inside the existing server `SlotCard`, and `PublishToVault`, which goes next to the bar. Each one shows its own state straight away, sends the request through `api` + `unwrap`, then calls `router.refresh()` so the server `ProductionResults` re-reads `GET /api/productions/{id}` and the bar shows the backend's `budget_recovery` (approach A in the spec). `/vault` becomes a server list on `GET /api/vault`. The Mock data banners come off only after backend #25 is merged.

**Tech Stack:** Next.js 16 App Router (`cacheComponents`, `io()` from `next/cache`), TypeScript strict, Tailwind 4, shadcn/ui `Button` and `Dialog`, lucide icons, `openapi-fetch` (`api`, `serverApi`), vitest + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-29-script-results-design.md`

**Worktree:** `C:\Users\Emanuel Marcu\Documents\Github\deal-os-29`, branch `fe/29-script-results`. Run every command from the worktree root. First run `pnpm install` in `frontend/` because a fresh worktree has no `node_modules`. Read `frontend/AGENTS.md` before writing route code.

## Global Constraints

- No euro arithmetic in the frontend. The bar shows `analysis.budget_recovery` exactly as the backend sends it. `lib/pricing.ts` is not changed. `toCents` + `formatEurWhole` are only for display. Parsing the typed price into a number is input parsing, not arithmetic.
- `PATCH /api/slots/{slot_id}` bodies, verbatim: `{ status: "approved" }`, `{ status: "rejected" }`, `{ value_eur: <number> }`.
- Slots can be reviewed only when their status is `draft`, `approved` or `rejected`. `published`, `reserved` and `sold` slots show their status and no actions.
- Price input: a number above 0 with at most two decimals, and `.` or `,` as the decimal mark. Error copy, verbatim: `Enter a price above €0, with at most two decimals`.
- Publish copy, verbatim: dialog title `Publish to the Vault?`, body `Publish {N} approved {slot|slots} to the Inventory Vault.`, buttons `Cancel` / `Publish`. Result: `Published {N} {slot|slots}` with a `View in the Vault` link to `/vault`, or `Nothing new to publish` when the list is empty. Disabled reason: `Approve a slot to publish it`.
- Error copy comes from `actionErrorMessage` (`lib/setup.ts`).
- Every interactive target is at least 44 px (`min-h-11`). Toggles use `aria-pressed`. Errors use `role="alert"`. Icons next to text are `aria-hidden`.
- Design rules: follow Apple HIG (apple-hig-expert) and run `/impeccable audit` after the UI changes.
- No edits outside `frontend/`, apart from this plan and the spec.

## Review Focus

- A double click on Approve, Reject or Save price must send exactly one `PATCH`. → Task 2 test `sends one PATCH on a double click`.
- Prices typed as `0`, `-3`, `12.345`, `abc` or left blank must send nothing and show the error inline. → Task 1 test `rejects zero, negative, three-decimal, non-numeric and blank prices`; Task 2 test `shows the price error and sends nothing for an invalid price`.
- If a `PATCH` fails (the backend is down or returns 422), the card must go back to its previous status and show the error. → Task 2 test `rolls back the status and shows the error when the PATCH fails`.
- If Publish runs when every approved slot was already published, it must say `Nothing new to publish` and must not crash. → Task 3 test `says nothing new when the backend publishes no slots`.
- If `/vault` is empty or the backend is down, it must show the empty state or `LoadError`, not a blank page. → Task 4 tests `shows the empty state with a link to Script-to-Sponsors` and `shows LoadError when the backend fails`.

---

### Task 1: Slot review rules (`lib/slot-review.ts`)

**Covers:** AC4 (price edit input), AC5 (publish counts and copy).

**Files:**
- Create: `frontend/lib/slot-review.ts`
- Test: `frontend/lib/slot-review.test.ts`

**Interfaces:**
- Consumes: the `Slot` type from `lib/production.ts`.
- Produces:
  - `const PRICE_ERROR = "Enter a price above €0, with at most two decimals"`
  - `function parsePriceInput(text: string): { ok: true; valueEur: number } | { ok: false; error: string }`
  - `function canReview(status: Slot["status"]): boolean`, which is true only for `draft`, `approved` and `rejected`
  - `function approvedCount(slots: readonly Slot[]): number`
  - `function slotNoun(n: number): "slot" | "slots"`

- [x] **Step 1: Write the failing tests**

```ts
it("parses whole and decimal prices with a dot or a comma", () => {
  expect(parsePriceInput("1500")).toEqual({ ok: true, valueEur: 1500 });
  expect(parsePriceInput(" 1500.5 ")).toEqual({ ok: true, valueEur: 1500.5 });
  expect(parsePriceInput("99,99")).toEqual({ ok: true, valueEur: 99.99 });
});
it("rejects zero, negative, three-decimal, non-numeric and blank prices", () => {
  for (const t of ["0", "-3", "12.345", "abc", "", "  ", "1e3", "1.000.000"])
    expect(parsePriceInput(t)).toEqual({ ok: false, error: PRICE_ERROR });
});
it("allows review only of draft, approved and rejected slots", () => {
  expect(["draft", "approved", "rejected"].every((s) => canReview(s as Slot["status"]))).toBe(true);
  expect(["published", "reserved", "sold"].some((s) => canReview(s as Slot["status"]))).toBe(false);
});
it("counts approved slots in the fixture", () => {
  expect(approvedCount((fixture as ProductionAnalysis).slots)).toBe(2); // contracts/mocks/production_analysis.json
});
it("picks the noun by count", () => {
  expect([slotNoun(1), slotNoun(0), slotNoun(2)]).toEqual(["slot", "slots", "slots"]);
});
```

- [x] **Step 2: Run them and check they fail.** `cd frontend; pnpm vitest run lib/slot-review.test.ts`. Expected: FAIL because the module isn't found.
- [x] **Step 3: Implement the five exports.** `parsePriceInput` trims the text, matches `/^\d+([.,]\d{1,2})?$/`, swaps `,` for `.`, converts with `Number`, and rejects anything that isn't above 0.
- [x] **Step 4: Run them and check they pass.** Run the same command. Expected: PASS.
- [x] **Step 5: Commit.** `git add frontend/lib/slot-review.ts frontend/lib/slot-review.test.ts`, then `git commit -m "Slot review rules: price input, reviewable statuses, counts (#29)"`.

### Task 2: Approve, reject and price edit on the slot card (`SlotActions`)

**Covers:** AC2 (the bar follows through refresh), AC3 (the accordion is unchanged), AC4 (PATCH persists).

**Files:**
- Create: `frontend/components/production/SlotActions.tsx` (`"use client"`)
- Modify: `frontend/components/production/SlotCard.tsx`. Render `<SlotActions slot={slot} />` at the end of the card. Drop the status from `facts` only when `SlotActions` shows it, so the status isn't shown twice.
- Test: `frontend/components/production/SlotActions.test.tsx`

**Interfaces:**
- Consumes: `api`, `unwrap` (`lib/api`), `actionErrorMessage` (`lib/setup`), `parsePriceInput`, `canReview` (Task 1), `formatEurWhole` and `toCents` for the prefilled value, and `useRouter().refresh`.
- Produces: `function SlotActions({ slot }: { slot: Slot }): JSX.Element`. It also moves `LEVEL_LABEL` and `STATUS_LABEL` from `SlotCard.tsx` into `lib/production.ts` as exports, because `SlotActions` needs the status labels and Task 4 needs both.

The behaviour, in the order the tests check it:
- If the slot can be reviewed, show **Approve** and **Reject** toggle buttons with `aria-pressed` set from the shown status, and an **Edit price** button. Otherwise show only the status label.
- Click Approve or Reject: the shown status switches at once and `PATCH /api/slots/{slot_id}` is sent with `{ params: { path: { slot_id } }, body: { status } }`. On success, `refresh()`. On failure, go back to `slot.status` and show the error.
- Edit price: opens a text input labelled `Price in euros`, prefilled with the current value, with **Save** and **Cancel**. Enter or Save parses the text. If it's invalid, show `PRICE_ERROR` and send nothing. If it's valid, send `{ value_eur }`, then refresh and close the input. Escape or Cancel closes it without sending.
- While a request is in flight, every action is disabled and a ref lock stops a second send.
- When the props change after a refresh (new `slot.status` or `slot.value_eur`), the local state starts again from the props. Keying the component on both is enough.

- [x] **Step 1: Write the failing tests.** Mock `@/lib/api` (`api.PATCH`) and `next/navigation` the way `components/setup/AddBrandForm.test.tsx` does. Use draft, approved and published slots from `contracts/mocks/production_analysis.json`.
  - `approves a draft slot and refreshes`: expect `patch` called with `("/api/slots/{slot_id}", { params: { path: { slot_id: <id> } }, body: { status: "approved" } })`. Approve has `aria-pressed="true"` before the promise resolves, and `refresh` is called once.
  - `rejects an approved slot`: expect the body `{ status: "rejected" }`.
  - `sends one PATCH on a double click`: `patch` never resolves, `dblClick` Approve, and `patch` is called exactly once.
  - `rolls back the status and shows the error when the PATCH fails`: `patch` returns `{ error: {detail:"x"}, response: new Response(null,{status:500}) }`. Afterwards Approve has `aria-pressed="false"`, there's a `role="alert"`, and `refresh` is not called.
  - `saves a new price on Enter`: Edit price, clear the input, type `2400,50{Enter}`. Expect the body `{ value_eur: 2400.5 }`, the input is gone and `refresh` is called.
  - `shows the price error and sends nothing for an invalid price`: type `0{Enter}`. The alert text equals `PRICE_ERROR` and `patch` is not called.
  - `closes the price input on Escape without sending`.
  - `shows only the status for a published slot`: there are no Approve, Reject or Edit price buttons, and the text `Published` is shown.
- [x] **Step 2: Run them and check they fail.** `pnpm vitest run components/production/SlotActions.test.tsx`. Expected: FAIL because the module isn't found.
- [x] **Step 3: Implement `SlotActions` and wire it into `SlotCard`.**
- [x] **Step 4: Run the new tests, plus `components/production/ProductionResults.test.tsx` to catch regressions in the accordion and the unsafe-scene flag.** Expected: PASS. If `ProductionResults.test.tsx` fails only because the status text moved, update those assertions to the new location.
- [x] **Step 5: Commit.** Message: `Approve, reject and price edit on slot cards (#29)`.

### Task 3: Publish to Vault (`PublishToVault`)

**Covers:** AC5 (confirmation, then the publish call).

**Files:**
- Create: `frontend/components/production/PublishToVault.tsx` (`"use client"`)
- Modify: `frontend/components/production/ProductionResults.tsx`. Render `<PublishToVault productionId={production.id} approved={approvedCount(slots)} />` with the `BudgetRecoveryBar`, in one sticky row, so the button stays in reach while the bar is pinned.
- Test: `frontend/components/production/PublishToVault.test.tsx`

**Interfaces:**
- Consumes: `api.POST("/api/productions/{production_id}/publish", { params: { path: { production_id } } })`, `unwrap`, `actionErrorMessage`, `slotNoun` and `approvedCount` (Task 1), `Dialog*` from `components/ui/dialog.tsx`, and `refresh`.
- Produces: `function PublishToVault({ productionId, approved }: { productionId: number; approved: number }): JSX.Element`

- [x] **Step 1: Write the failing tests.**
  - `is disabled with a reason when no slot is approved`: with `approved={0}`, the button `Publish to Vault` is disabled and the text `Approve a slot to publish it` is shown.
  - `asks for confirmation and sends nothing on Cancel`: with `approved={2}`, click the button. The dialog has the title `Publish to the Vault?` and the text `Publish 2 approved slots to the Inventory Vault.` Click Cancel, and `post` is not called.
  - `publishes on confirm, reports the count and refreshes`: `post` resolves `{ published_slot_ids: [3, 8] }`. Afterwards `post` was called with the path and `production_id: 1`, the text `Published 2 slots` is shown, the link `View in the Vault` has `href="/vault"`, and `refresh` was called.
  - `says nothing new when the backend publishes no slots`: `post` resolves `{ published_slot_ids: [] }`, and the text `Nothing new to publish` is shown.
  - `shows the error in the dialog and keeps it open when publishing fails`.
  - `publishes once on a double click of Publish`.
- [x] **Step 2: Run them and check they fail.**
- [x] **Step 3: Implement it and wire it into `ProductionResults`.** Add one test to `ProductionResults.test.tsx`: `shows Publish to Vault next to the bar with the approved count`, where the fixture has 2 approved slots and the button is enabled.
- [x] **Step 4: Run `components/production/` and check it passes.** `pnpm vitest run components/production`. Expected: PASS.
- [x] **Step 5: Commit.** Message: `Publish to Vault with confirmation (#29)`.

### Task 4: Inventory Vault list (`/vault`)

**Covers:** AC5 (published slots show in `/vault` with production, scene, category, level, price and status).

**Files:**
- Create: `frontend/components/vault/VaultList.tsx` (an async server component), `frontend/components/vault/VaultSkeleton.tsx`
- Modify: `frontend/app/(console)/vault/page.tsx`. It gets a header with the title `Inventory Vault` and the description `Every sellable slot across the group's productions.`, then `<Suspense fallback={<VaultSkeleton />}><VaultList /></Suspense>`. Remove the `WorkspacePlaceholder` use.
- Test: `frontend/components/vault/VaultList.test.tsx`, and a route test in the same file or next to `Page.test.tsx`.

**Interfaces:**
- Consumes: `await io()` and then `serverApi.GET("/api/vault")` (no filters; #31 adds them), `unwrap`, `LoadError`, `loadErrorMessage` (`lib/creators`), `formatEurWhole`, `toCents`, `categoryLabel` (exported from `SlotCard.tsx`), and `LEVEL_LABEL` and `STATUS_LABEL` (`lib/production.ts`, from Task 2).
- Produces: `async function VaultList(): Promise<JSX.Element>`

Each row shows: the production title, `Scene {n} · {scene_heading}`, the category, the level (or `—`), the price as `formatEurWhole(toCents(value_eur))`, and the status label. It's a semantic `<table>` from `md` up and stacked rows below that.

- [x] **Step 1: Write the failing tests.** Mock `@/lib/api.server` and `next/cache` the way `ProductionResults.test.tsx` does, and use `contracts/mocks/vault.json`.
  - `lists every vault slot with production, scene, category, level, price and status`: one row per fixture slot, and the first row's cells match the fixture values.
  - `fetches the vault after io()`.
  - `shows the empty state with a link to Script-to-Sponsors`: `[]` shows `No published slots yet` and a link to `/script-to-sponsors`.
  - `shows LoadError when the backend fails`.
  - The route test `renders the Inventory Vault heading`.
- [x] **Step 2: Run them and check they fail.**
- [x] **Step 3: Implement it.**
- [x] **Step 4: Run `pnpm vitest run components/vault components/production` and check it passes.**
- [x] **Step 5: Commit.** Message: `Inventory Vault list on GET /api/vault (#29)`.

### Task 5: Real data, banners off, checks and PR

**Covers:** AC1 (no fixture, banner gone), AC2–AC5 on real data, and AC6 (`pnpm check:fe`).

**Status (Dec 12):** Tasks 1–4 merged in PR #98, after #25 (PR #87). Rule #104 (CLAUDE.md) then forbade rebasing `main` into an open PR's branch and running full checks locally, so Task 5 became a follow-up branch `fe/29-real-data` from fresh `main`, and Steps 1, 2 and 5 changed as noted.

- [x] **Step 1: Start from the real backend.** Branched `fe/29-real-data` from `main` at #98's merge (it already has #25). No rebase.
- [x] **Step 2: Remove the banners.** Already done: the review pipeline removed both banners and changed `Page.test.tsx` to assert their absence when it merged #98.
- [x] **Step 3: Check it on real data.** `pnpm dev`'s ports were in use, so the backend ran on 8001 (a scratch launcher adding CORS for 3001; no backend edit) against a copy of `data/`, and the frontend on 3001. Script A was uploaded as production 6 (6 slots, scene 5 unsafe).
  - Approved food delivery and ride hailing, rejected tickets. The bar read `Budget €250,000 → €48,000 covered by 2 approved slots (19.2%)`, the same as `budget_recovery` (48000, 2, 19.2).
  - Edited the ride-hailing price to `18500,50` and reloaded: the price `€18,500.50`, the approve/reject state and the bar `€42,500.50 … (17%)` all matched `budget_recovery` (42500.5, 17) to the cent.
  - Scene 5 shows `Unsafe scene: Drunk driving` and no slot.
  - Publish to Vault: the dialog said `Publish 2 approved slots to the Inventory Vault.` and then `Published 2 slots`. `/vault` listed both slots with production, scene, category, level, price and `Published`.
  - A second publish returned `{"published_slot_ids":[]}` (the button is disabled at 0 approved, so the UI can't send it; the `Nothing new to publish` copy is covered by a test).
- [x] **Step 4: Run the UI audit.** `/impeccable audit`: 18/20, no P0 or P1. The detector's only hit was the Next dev indicator (false positive). Three P2s were fixed test-first:
  - The approve hint was shown next to the publish result → hidden while a result shows (`PublishToVault.test.tsx`: `shows only the result, not the approve hint, once the approved slots are published`).
  - The price error wasn't tied to its input → `aria-describedby` (`ties the price error to the price input`).
  - Focus fell to the page when the price editor closed → it returns to Edit price (`returns focus to Edit price when the price editor closes`).
- [x] **Step 5: Scoped checks (rule #104 replaces `pnpm check:fe`).** `pnpm --dir frontend test components/production` (58 passed), `eslint` on the touched files and `pnpm --dir frontend typecheck`, all exit 0. CI runs the full suite.
- [x] **Step 6: Open the PR.** `gh pr create` with `Closes #29`, then stop (rule #104: no `gh pr checks --watch`).
