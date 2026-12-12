# #53 Setup workspace: organization, own brands and sponsors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new organization can be created, switched to, and given own brands and sponsors from the console, on the real backend (#51).

**Architecture:** An `OrgGate` server component in the console layout shows the first-run screen in place of a workspace when the `deal_os_org` cookie names no existing org. The top bar gets an org switcher; selecting sets the cookie and calls `router.refresh()`. `/setup` reads three lists in server components (`serverApi`, `io()`, `<Suspense>`), and client forms mutate through the browser `api` and then refresh. Pure rules (gate decision, error copy, sponsor draft) live in `lib/setup.ts` and are unit-tested.

**Tech Stack:** Next.js 16.5 App Router (`cacheComponents: true`), React 19.3, Tailwind 4, shadcn (`base-nova`, on Base UI), lucide-react, openapi-fetch, Vitest 5 + jsdom + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-53-setup-workspace-design.md`

## Global Constraints

- Never show a fixture or optimistic row as an organization's data: lists show only what the backend returned, re-read with `router.refresh()` after each mutation.
- Per-request work (cookie, fetch) sits under `<Suspense>` and calls `await io()` from `next/cache` before the backend call, as `ConsoleTopBar` and `CreatorList` do.
- Read `frontend/AGENTS.md` and the relevant guide in `frontend/node_modules/next/dist/docs/` before Next-specific code (layouts, `useRouter`, `cache`).
- `X-Org-Id` is set only by `orgMiddleware` in `lib/api.ts`; the selection is only ever written with `setOrgId` from `lib/org.ts`. Do not add a second mechanism.
- Every click target at least 44px (`min-h-11`), text contrast at least 4.5:1, never colour alone (Apple HIG). Run `/impeccable audit` after the UI is built.
- Backend error text (`detail`) is shown verbatim for 409 and 422; copy for other failures comes from `actionErrorMessage` (Task 1).
- Types come from generated `lib/types.ts` (never hand-edited): `components["schemas"]["Organization" | "Entity" | "EntityCreate" | "Sponsor" | "SponsorCreate" | "CompetitorExpansion" | "CreatorSummary"]`.
- No agent code reviews (CLAUDE.md): no reviewer subagents, no `/code-review`, no whole-branch review. Verify with tests and `pnpm check:fe`.
- Commands run from `frontend/` unless stated. `gh` is not on this machine's PATH: call it as `& "C:\Program Files\GitHub CLI\gh.exe"` from PowerShell. Fetch before every push (Raul's review pipeline commits to FE branches). Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Out of scope: adding creators, CSV import, setup checklist, editing a saved sponsor, partner flag, budget tier (#54 and later).

## Review Focus

1. A stale cookie (org gone after `pnpm data:pull` or a DB reset) shows the first-run screen, not a 404 error on every workspace → test in Task 3.
2. Backend down when the gate runs shows `LoadError` with Retry, not the first-run form (which could not work) → test in Task 3.
3. A double click or a second Enter while a create/add/save is pending sends one request: submit buttons are disabled while pending → tests in Tasks 2, 6 and 7.
4. Whitespace-only names (organization, brand, sponsor) are never sent; the button stays disabled → tests in Tasks 2, 6 and 7.
5. An own brand still used by creators (DELETE 409 "X is still used by N creators and M productions") shows that message on its row and the row stays → test in Task 5.

---

### Task 1: Pure rules in `lib/setup.ts` (AC1, AC4, AC5)

**Files:**
- Create: `frontend/lib/setup.ts`, `frontend/lib/setup.test.ts`

**Interfaces:**
- Produces:
  - `type Organization`, `type Entity`, `type Sponsor`, `type SponsorCreate`, `type CompetitorExpansion`, `type EntityKind = Entity["kind"]` (re-exported from `lib/types.ts` schemas).
  - `resolveOrg(orgs: Organization[], cookieId: string | null): Organization | null` — the org whose `String(id)` equals `cookieId`, else `null` (no fallback to the first org: design choice A).
  - `ENTITY_KINDS: readonly { value: EntityKind; label: string }[]` = label "Label", agency "Agency", production_company "Production company", event "Event", in that order.
  - `actionErrorMessage(error: unknown): string` — `ApiError` 409/422 → the backend `detail` string (or body string); `BackendUnreachableError` → "Can't reach the backend. Start it with pnpm dev, then retry."; other `ApiError` → "The backend answered with an error (STATUS)."; anything else → "Something went wrong. Try again."
  - `interface SponsorDraft { brand: string; category: string; competitors: string[]; cooldownDays: number; adjacentCategories: string[]; nameVariants: string[] }`
  - `draftFromSuggestion(brand: string, s: CompetitorExpansion): SponsorDraft` — brand trimmed, fields copied.
  - `emptyDraft(brand: string): SponsorDraft` — category "", competitors [], cooldownDays 60, adjacentCategories [], nameVariants [].
  - `parseCooldown(raw: string): number | null` — whole number 0–365 after trim, else `null`.
  - `draftToCreate(d: SponsorDraft): SponsorCreate | null` — `null` when brand or category is blank after trim; else `{ brand, category, competitors, cooldown_days, adjacent_categories, name_variants }` with trimmed brand/category.

- [ ] **Step 1: Write the failing tests** in `lib/setup.test.ts`:
  - `resolveOrg` returns org 2 for `"2"`, `null` for `"9"`, `null` for `null`, `null` for `[]` with `"1"`.
  - `actionErrorMessage(new ApiError(409, { detail: "Pepsi is already in the catalog" }))` === `"Pepsi is already in the catalog"`; 422 with `{ detail: "Unknown category: sodas" }` → that text; `new ApiError(500, {})` → `"The backend answered with an error (500)."`; `new BackendUnreachableError(new TypeError())` → the unreachable copy; `new Error("x")` → `"Something went wrong. Try again."`.
  - `draftFromSuggestion("  Pepsi ", fixture)` (fixture = `contracts/mocks/sponsor_suggestion.json`) has brand `"Pepsi"`, category `"soft_drinks"`, cooldownDays 60, nameVariants `["Pepsi","Pepsi Max","PepsiCo"]`.
  - `emptyDraft("Zara").cooldownDays` === 60 and category `""`.
  - `parseCooldown`: `"60"`→60, `" 0 "`→0, `"365"`→365, `"366"`→null, `"-1"`→null, `"1.5"`→null, `""`→null, `"abc"`→null.
  - `draftToCreate` returns `null` for category `"  "` and for brand `""`; for the Pepsi draft returns snake_case keys with `cooldown_days: 60` and `adjacent_categories: ["energy_drinks"]`.
- [ ] **Step 2: Run `pnpm vitest run lib/setup.test.ts`** — expected FAIL (module not found).
- [ ] **Step 3: Implement `lib/setup.ts`** with the signatures above. Read `detail` the way `isUnknownOrgError` in `lib/creators.ts` does.
- [ ] **Step 4: Run `pnpm vitest run lib/setup.test.ts`** — expected PASS.
- [ ] **Step 5: Commit** `lib/setup.ts lib/setup.test.ts` — "Setup rules: org gate, error copy, sponsor draft (#53)".

### Task 2: `CreateOrgForm` (AC1)

**Files:**
- Create: `frontend/components/CreateOrgForm.tsx`, `frontend/components/CreateOrgForm.test.tsx`

**Interfaces:**
- Consumes: `actionErrorMessage`, `Organization` (Task 1); `api`, `unwrap` (`lib/api.ts`); `setOrgId` (`lib/org.ts`).
- Produces: `CreateOrgForm({ onCreated }: { onCreated?: (org: Organization) => void })` — client component. Field labelled "Organization name", submit button "Create organization". On submit: `POST /api/orgs` with `{ name: trimmed }` → `setOrgId(String(org.id))` → `onCreated?.(org)` → `router.push("/setup")` → `router.refresh()`. Error → `actionErrorMessage` text under the field (`role="alert"`), field keeps its text.

- [ ] **Step 1: Write the failing tests** (mock `@/lib/api` and `next/navigation` as `BriefIntake.test.tsx` does; mock `@/lib/org` `setOrgId`):
  - button disabled while the field is empty or `"   "`.
  - typing "Studio Two" and submitting posts `("/api/orgs", { body: { name: "Studio Two" } })`, then `setOrgId("7")`, `push("/setup")`, `refresh()` in that order, and calls `onCreated` with the org.
  - while the POST is pending the button is disabled and a second Enter sends no second POST.
  - a 409 `{ detail: "An organization with this name already exists" }` shows that text and the field still holds "Studio Two"; `setOrgId` not called.
- [ ] **Step 2: Run `pnpm vitest run components/CreateOrgForm.test.tsx`** — expected FAIL.
- [ ] **Step 3: Implement `components/CreateOrgForm.tsx`** (`<form>` with `onSubmit`, `useState` pending flag, `Button` from `components/ui/button`).
- [ ] **Step 4: Run the test** — expected PASS.
- [ ] **Step 5: Commit** — "Create organization form (#53)".

### Task 3: `OrgGate` and the first-run screen in the console layout (AC1)

**Files:**
- Create: `frontend/components/OrgGate.tsx`, `frontend/components/FirstRun.tsx`, `frontend/components/OrgGate.test.tsx`, `frontend/components/FirstRun.test.tsx`
- Modify: `frontend/lib/org.server.ts`, `frontend/app/(console)/layout.tsx`, `frontend/components/ConsoleTopBar.tsx`

**Interfaces:**
- Consumes: `resolveOrg`, `Organization` (Task 1); `CreateOrgForm` (Task 2); `LoadError`, `loadErrorMessage` (`lib/creators.ts`).
- Produces:
  - `getServerOrgs(): Promise<Organization[]>` in `lib/org.server.ts`, wrapped in React `cache()` so the gate and the top bar share one `GET /api/orgs` per request; it calls `unwrap(serverApi.GET("/api/orgs"))` and throws on failure (callers decide). Import `serverApi` from `./api.server`.
  - `OrgGate({ children }: { children: React.ReactNode })` — async server component: `await io()`, read `getServerOrgId()` and `getServerOrgs()`. Org resolved → `children`. Not resolved → `<FirstRun orgs={orgs} />`. Fetch throws `BackendUnreachableError` or `ApiError` ≥ 500 → `<LoadError message={loadErrorMessage(error)} />`; other errors rethrow.
  - `FirstRun({ orgs }: { orgs: Organization[] })` — client: `h1` "Create your organization", one line of explanation, `CreateOrgForm`; when `orgs.length > 0`, a section "Or open an existing one" with one button per org name; clicking → `setOrgId(String(id))` → `router.refresh()`.
  - Layout: `<main>` content becomes `<Suspense fallback={null}><OrgGate>{children}</OrgGate></Suspense>`.
  - `ConsoleTopBar` uses `getServerOrgs()` instead of its own `serverApi.GET` call (same catch behaviour); its existing tests must still pass (update the mock target to `@/lib/org.server` if needed).

- [ ] **Step 1: Write the failing tests.** `OrgGate.test.tsx` (mock `@/lib/org.server` for `getServerOrgId` and `getServerOrgs`, `next/cache` `io`, `next/navigation`; render `await OrgGate({ children: <p>workspace</p> })`):
  - cookie "1" with orgs [1, 2] → "workspace" shown, no "Create your organization".
  - cookie `null` with orgs [1] → heading "Create your organization" and a button "Global Records Group".
  - stale cookie "9" with orgs [1, 2] → first-run screen.
  - cookie `null` with orgs [] → first-run screen, no "Or open an existing one".
  - `getServerOrgs` rejects with `BackendUnreachableError` → `role="alert"` with "Can't reach the backend", no create form.
  - `io` is called before `getServerOrgs`.
  `FirstRun.test.tsx`: clicking "Studio Two" calls `setOrgId("2")` then `refresh()`.
- [ ] **Step 2: Run `pnpm vitest run components/OrgGate.test.tsx components/FirstRun.test.tsx`** — expected FAIL.
- [ ] **Step 3: Implement** `getServerOrgs`, `OrgGate`, `FirstRun`, wire the layout, switch `ConsoleTopBar` to `getServerOrgs`.
- [ ] **Step 4: Run `pnpm vitest run components`** — expected PASS (including `ConsoleTopBar.test.tsx`).
- [ ] **Step 5: Check by hand:** `pnpm dev` from the repo root, delete the `deal_os_org` cookie in the browser, open `/creators` → first-run screen with the demo org listed; click it → the Creators list loads.
- [ ] **Step 6: Commit** — "Organization gate and first-run screen (#53)".

### Task 4: Org switcher in the top bar (AC3)

**Files:**
- Create (shadcn CLI, from `frontend/`, the project's own `shadcn` dependency): `components/ui/dropdown-menu.tsx` via `pnpm shadcn add dropdown-menu`
- Create: `frontend/components/OrgSwitcher.tsx`, `frontend/components/OrgSwitcher.test.tsx`
- Modify: `frontend/components/TopBar.tsx`, `frontend/components/TopBar.test.tsx`, `frontend/components/ConsoleTopBar.tsx`, `frontend/components/ConsoleTopBar.test.tsx`, `frontend/app/(console)/layout.tsx`

**Interfaces:**
- Consumes: `Organization`, `resolveOrg` (Task 1); `CreateOrgForm` (Task 2); `getServerOrgs` (Task 3); `Dialog*` from `components/ui/dialog.tsx`.
- Produces:
  - `TopBarProps` becomes `{ orgs: Organization[]; currentOrgId: string | null; onAnalyzeUrl?: () => void }` (replaces `orgName`). Layout fallback: `<TopBar orgs={[]} currentOrgId={null} />`.
  - `OrgSwitcher({ orgs, currentOrgId }: { orgs: Organization[]; currentOrgId: string | null })` — trigger button shows the current org's name, or "No organization" when unresolved, with a chevron; `aria-label` "Switch organization". Menu: one radio item per org (current checked), separator, "New organization". Selecting another org → `setOrgId(String(id))` → `router.refresh()`; selecting the current one does nothing. "New organization" opens a `Dialog` titled "New organization" containing `CreateOrgForm` with `onCreated` closing the dialog.
  - `ConsoleTopBar` passes `orgs` (empty on backend failure, as today) and `currentOrgId` from `getServerOrgId()`.

- [ ] **Step 1: Write the failing tests** in `OrgSwitcher.test.tsx` (mock `@/lib/org`, `next/navigation`, `@/lib/api`):
  - trigger shows "Studio Two" for `currentOrgId="2"`; "No organization" for `"9"`.
  - opening the menu lists both orgs and "New organization"; "Studio Two" is checked.
  - choosing "Global Records Group" calls `setOrgId("1")` then `refresh()`; choosing the current org calls neither.
  - choosing "New organization" opens a dialog with the "Organization name" field.
  Update `TopBar.test.tsx` and `ConsoleTopBar.test.tsx` to the new props (the "shows the name" and "No organization" cases now assert the switcher trigger text).
- [ ] **Step 2: Run `pnpm vitest run components/OrgSwitcher.test.tsx components/TopBar.test.tsx components/ConsoleTopBar.test.tsx`** — expected FAIL.
- [ ] **Step 3: Add the dropdown via the shadcn CLI, implement `OrgSwitcher`, put it in `TopBar` where the org name was, update `ConsoleTopBar` and the layout fallback.**
- [ ] **Step 4: Run the tests** — expected PASS.
- [ ] **Step 5: Commit** — "Organization switcher in the top bar (#53)".

### Task 5: `/setup` route, sidebar item and the three lists (AC2, AC4 delete)

**Files:**
- Create: `frontend/app/(console)/setup/page.tsx`, `frontend/components/setup/BrandList.tsx`, `frontend/components/setup/SponsorList.tsx`, `frontend/components/setup/SetupCreatorList.tsx`, `frontend/components/setup/DeleteRowButton.tsx`, `frontend/components/setup/SetupSkeletons.tsx`, `frontend/components/setup/SetupLists.test.tsx`, `frontend/components/setup/DeleteRowButton.test.tsx`
- Modify: `frontend/lib/workspaces.ts`, `frontend/lib/workspaces.test.ts`

**Interfaces:**
- Consumes: `ENTITY_KINDS`, `actionErrorMessage`, types (Task 1); `serverApi`, `api`, `unwrap`; `LoadError`, `loadErrorMessage`.
- Produces:
  - `WORKSPACES` gains `{ href: "/setup", label: "Setup", icon: Settings }` as the last item; `WorkspaceHref` includes `"/setup"`.
  - `BrandList()`, `SponsorList()`, `SetupCreatorList()` — async server components; each `await io()`, then `GET /api/entities` / `/api/sponsors` / `/api/creators`; on error `<LoadError message={loadErrorMessage(error)} />`. Each section has an `h2` ("Your brands", "Sponsors", "Creators") with the count, and an empty state: "No own brands yet." / "No sponsors yet." / "No creators yet. Adding creators comes next."
  - Brand row: name + kind label from `ENTITY_KINDS` + `DeleteRowButton`. Sponsor row: brand, category, first 3 competitors then "+N", "N days cooldown", `DeleteRowButton`. Creator row: name + "Roster" or "Watchlist".
  - `DeleteRowButton({ path, id, label }: { path: "/api/entities/{entity_id}" | "/api/sponsors/{sponsor_id}"; id: number; label: string })` — client; icon button `aria-label` "Delete {label}"; `DELETE` → `router.refresh()`; on error shows `actionErrorMessage` next to the row (`role="alert"`); disabled while pending.
  - `page.tsx`: `h1` "Setup", one line of description, then three `<Suspense fallback={<SetupListSkeleton label=…/>}>` sections. Slots for the add forms (Tasks 6, 7) sit above the brand and sponsor lists.

- [ ] **Step 1: Write the failing tests.** `SetupLists.test.tsx` (mock `@/lib/api.server`, `next/cache`, `next/navigation`): `BrandList` renders "Global Records" with "Label" and "Production company" from `contracts/mocks/entities.json`; `SponsorList` with a sponsor of 5 competitors shows 3 names and "+2" and "60 days cooldown"; each list's empty state text for `[]`; a 500 renders `role="alert"`; `io` called before `GET`. `DeleteRowButton.test.tsx`: click calls `DELETE` with `{ params: { path: { entity_id: 3 } } }` then `refresh()`; a 409 `{ detail: "Global Records is still used by 4 creators and 0 productions" }` shows that text and `refresh` is not called. Extend `workspaces.test.ts`: `activeWorkspace("/setup")` === `"/setup"`.
- [ ] **Step 2: Run `pnpm vitest run components/setup lib/workspaces.test.ts`** — expected FAIL.
- [ ] **Step 3: Implement** the lists, `DeleteRowButton` (map `path` to the right path param name: `entity_id` or `sponsor_id`), skeletons, page and sidebar item.
- [ ] **Step 4: Run the tests** — expected PASS.
- [ ] **Step 5: Commit** — "Setup workspace with brands, sponsors and creators lists (#53)".

### Task 6: Add own brand (AC4)

**Files:**
- Create: `frontend/components/setup/AddBrandForm.tsx`, `frontend/components/setup/AddBrandForm.test.tsx`
- Modify: `frontend/app/(console)/setup/page.tsx`

**Interfaces:**
- Consumes: `ENTITY_KINDS`, `EntityKind`, `actionErrorMessage` (Task 1); `api`, `unwrap`.
- Produces: `AddBrandForm()` — client; field "Brand name", native `<select>` "Kind" (default "label", options from `ENTITY_KINDS`), button "Add brand". Submit → `POST /api/entities` `{ name: trimmed, kind }` → clear the name → `router.refresh()`. Error → message under the form; name kept. Disabled while pending or name blank.

- [ ] **Step 1: Write the failing tests:** button disabled for `""` and `"  "`; adding "Vidra Productions" with kind "Production company" posts `{ body: { name: "Vidra Productions", kind: "production_company" } }`, then clears the field and calls `refresh()`; a second submit while pending sends no second POST; a 409 `{ detail: "Vidra Productions already exists" }` shows that text and keeps the name.
- [ ] **Step 2: Run `pnpm vitest run components/setup/AddBrandForm.test.tsx`** — expected FAIL.
- [ ] **Step 3: Implement `AddBrandForm` and place it above `BrandList` on the page.**
- [ ] **Step 4: Run the test** — expected PASS.
- [ ] **Step 5: Commit** — "Add own brand (#53)".

### Task 7: Add sponsor with suggestion (AC5)

**Files:**
- Create: `frontend/components/setup/AddSponsor.tsx`, `frontend/components/setup/AddSponsor.test.tsx`
- Modify: `frontend/app/(console)/setup/page.tsx`, `frontend/components/setup/SponsorList.tsx` (exposes the categories for the hint list)

**Interfaces:**
- Consumes: `SponsorDraft`, `draftFromSuggestion`, `emptyDraft`, `parseCooldown`, `draftToCreate`, `actionErrorMessage` (Task 1); `ChipInput` (`components/ChipInput.tsx`); `api`, `unwrap`.
- Produces: `AddSponsor({ knownCategories }: { knownCategories: string[] })` — client. `SponsorList` (Task 5) renders it above its rows (and above its empty state), passing the distinct categories of the sponsors it already fetched, so there is one `GET /api/sponsors` per render. If that fetch fails, `LoadError` shows and the add form does not.
  States and copy:
  1. Idle: field "Sponsor brand", button "Suggest details" (Enter submits; disabled when blank).
  2. Suggesting: button shows a spinner and "Suggesting…", field disabled, a skeleton draft with `aria-busy="true"` and `aria-label="Loading suggestion"`.
  3. Draft (from `draftFromSuggestion`, or `emptyDraft` after "Fill in by hand"): note "Suggested details. Check them before saving."; brand field read-only; **Category** text input with `list` → `<datalist>` of `knownCategories` plus the suggested category; **Competitors** and **Name variants** as `ChipInput`; **Cooldown** as a chip "60 days" that turns into a number input on click (`parseCooldown`; invalid → hint "Whole days, 0 to 365" and Save disabled); adjacent categories as read-only text "Adjacent: energy_drinks"; buttons "Save sponsor" and "Discard".
  4. Suggest failed: `actionErrorMessage` under the field with buttons "Retry" and "Fill in by hand".
  Save → `draftToCreate` → `POST /api/sponsors` → reset to idle → `router.refresh()`. 422 → message under Category; 409 and others → message above the Save button. Save disabled while pending, with "Saving…" (the backend reruns Layer 1 before answering).

- [ ] **Step 1: Write the failing tests** (mock `@/lib/api`, `next/navigation`; suggestion = `contracts/mocks/sponsor_suggestion.json`):
  - typing "Pepsi" + "Suggest details" posts `("/api/sponsors/suggest", { body: { brand: "Pepsi" } })`; while pending, "Suggesting…" and the `aria-busy` skeleton are shown and the field is disabled.
  - the draft shows category "soft_drinks", chips "Coca-Cola", "Fanta", "Dorna", cooldown "60 days", variant chips "Pepsi Max", "PepsiCo"; the brand field is read-only.
  - removing "Dorna", adding "Red Bull", changing the cooldown to 30, then Save posts `{ brand: "Pepsi", category: "soft_drinks", competitors: ["Coca-Cola","Fanta","Red Bull"], cooldown_days: 30, adjacent_categories: ["energy_drinks"], name_variants: ["Pepsi","Pepsi Max","PepsiCo"] }`, then the form returns to idle and `refresh()` is called.
  - a brand not in the seed catalog ("Zara Home") posts the suggest call and saves with whatever the suggestion returns (no client-side catalog lookup).
  - cooldown "400" shows "Whole days, 0 to 365" and disables Save; an empty category disables Save.
  - Save pending: "Saving…" and a second click sends no second POST.
  - a 422 `{ detail: "Unknown category: sodas" }` shows under Category; a 409 `{ detail: "Pepsi Max is already in the catalog" }` shows above Save, and the draft stays.
  - suggest rejects with 502 → error text, "Retry" re-posts the suggest call, "Fill in by hand" shows an empty draft with cooldown "60 days".
  - "Discard" returns to idle with an empty field.
- [ ] **Step 2: Run `pnpm vitest run components/setup/AddSponsor.test.tsx`** — expected FAIL.
- [ ] **Step 3: Implement `AddSponsor` as a small state machine (`idle | suggesting | draft | failed`) and render it from `SponsorList`; extend `SetupLists.test.tsx` so `SponsorList` passes `["soft_drinks"]` for two soft-drink sponsors.**
- [ ] **Step 4: Run the test** — expected PASS.
- [ ] **Step 5: Commit** — "Add sponsor with suggestion (#53)".

### Task 8: Verify on real data and open the PR (AC1–AC6)

**Files:** none new (fixes go in the owning task's files).

- [ ] **Step 1: Run `pnpm check:fe`** from the repo root — expected: lint, typecheck and tests all pass.
- [ ] **Step 2: Real-data run** with `pnpm dev` from the repo root (backend with `.env` keys):
  1. Clear the `deal_os_org` cookie → `/deal-room` shows "Create your organization" with the demo org listed (AC1).
  2. Create "Gate S3 Test" → lands on `/setup` with three empty lists (AC1, AC2).
  3. Add own brand "Test Label" (Label) → shows at once; delete it → gone; add it again (AC4).
  4. Add sponsor "Pepsi" (in the seed catalog) and "Zara Home" (not in it): the suggestion loads with a visible loading state; edit a chip; Save → both in the list (AC5).
  5. Reload → still "Gate S3 Test" in the switcher (AC3).
  6. Switch to the demo org → Creators and Setup show the demo data only; switch back → only the test org's rows; DevTools Network shows `X-Org-Id` changing on `/api/*` requests (AC3).
  Record the outcome of each step for the PR body.
- [ ] **Step 3: Run `/impeccable audit`** on `/setup`, the first-run screen and the switcher; fix material findings in the owning component, rerun `pnpm check:fe`.
- [ ] **Step 4: Tick the issue's checklist and acceptance criteria** (`gh issue edit 53`), commit any fixes, push `fe/53-setup-workspace`, and `gh pr create` with "Closes #53", the ticked criteria and the real-data results. Commit the spec and this plan with it.
- [ ] **Step 5: `gh pr checks --watch`** until `backend`, `frontend`, `contract` are green; fix red checks on the branch. Do not merge.
