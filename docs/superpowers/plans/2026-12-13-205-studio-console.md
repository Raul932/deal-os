<!-- Issue #205. Spec: docs/superpowers/specs/2026-12-13-205-studio-console-design.md -->

# PR A · Studio console foundation: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every console screen takes v0's palette, fonts, sidebar and page header.

**Architecture:** Token values and utilities change in `globals.css`; fonts in the root layout. The top bar's two parts (organization switcher, Analyzer) move into a new sidebar frame fed by the same server fetch. Shared small parts are ported once so the screen PRs do not each add them.

**Tech Stack:** Next.js 16 App Router, Tailwind 4, shadcn on Base UI, vitest + Testing Library. No new package.

**Spec:** `docs/superpowers/specs/2026-12-13-205-studio-console-design.md`. Source to copy from: `D:\Hackstage\v0-design` (`app/globals.css`, `app/layout.tsx`, `components/shell/app-shell.tsx`, `components/deal/bits.tsx`, `components/ui/{popover,switch,tabs}.tsx`).

## Global Constraints

- Read `frontend/AGENTS.md` and the Next docs it names before touching layouts.
- No new dependency, no lockfile change, no backend or `contracts/` change.
- Do not touch: `OfferCreatorCard.tsx`, `offer/BriefSummary.tsx`, `radar/Lead*.tsx`, `radar/RadarFeed.tsx`, `lib/radar.ts`, `vault/VaultBoard.tsx`, `vault/VaultSlots.tsx`, `CreatorAvatar.tsx`.
- Tests are written and committed, not run: the review pipeline runs them. Run only `pnpm --dir frontend typecheck` and `pnpm --dir frontend exec eslint <touched files>`.
- Never copy v0's mock data, names or timers.

## Review Focus

- Backend down: the sidebar still renders, with "No organization" and a working nav.
- Dynamic route (`/creators/[id]`): the sidebar streams in without a pathname read outside Suspense.
- Narrow window (<1024px): header shows, sidebar hidden, nothing scrolls sideways.
- Reduce-motion on: no rise, scan or pulse animation.
- A long organization name truncates in the switcher instead of widening the sidebar.

### Task 1: Tokens, fonts and utilities

**Files:** Modify `frontend/app/globals.css`, `frontend/app/layout.tsx`.

- [ ] **Step 1:** In `globals.css` `@theme inline`: `--font-sans: var(--font-grotesk), 'Space Grotesk', ui-sans-serif, system-ui, sans-serif`; `--font-mono: var(--font-jetbrains), 'JetBrains Mono', ui-monospace, monospace`; add `--color-surface: var(--surface)`, `--color-surface-2: var(--surface-2)`, `--color-clean: var(--severity-clean)`, `--color-warn: var(--severity-soft)`, `--color-block: var(--severity-hard)`, and the three `--animate-*` values from v0 lines 56–58. Add v0's `@keyframes rise`, `scan`, `pulse-dot`.
- [ ] **Step 2:** Replace the `.dark` block's values with v0's `:root` values (v0 lines 96–134), mapping `--severity-hard: oklch(0.67 0.2 18)`, `--severity-soft: oklch(0.82 0.14 78)`, `--severity-clean: oklch(0.78 0.15 160)`, and adding `--surface: oklch(0.185 0.014 258)`, `--surface-2: oklch(0.215 0.016 258)`.
- [ ] **Step 3:** Replace `.light-sheet`'s values with v0's `.paper` values (lines 140–158), mapping `--severity-hard: oklch(0.55 0.2 18)`, `--severity-clean: oklch(0.55 0.14 160)`, `--severity-soft: oklch(0.6 0.14 70)`. Keep `color-scheme: light` and `color: var(--foreground)`. Leave the app's `@media print` block as it is.
- [ ] **Step 4:** In `@layer base` add `.num, .tabular-nums { font-family: var(--font-mono); font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }`. After it add v0's `.scan-bar` and `.grid-floor`, then `@media (prefers-reduced-motion: reduce) { .animate-rise, .animate-scan, .animate-pulse-dot { animation: none; } }`.
- [ ] **Step 5:** In `app/layout.tsx` swap Geist for `Space_Grotesk({ subsets: ['latin', 'latin-ext'], variable: '--font-grotesk' })` and `JetBrains_Mono({ subsets: ['latin', 'latin-ext'], variable: '--font-jetbrains' })`; add `bg-background` to `<html>`; export `viewport = { colorScheme: 'dark', themeColor: '#11141b' }`. Keep the `dark` class, title and description.
- [ ] **Step 6:** Commit: `Studio console: palette, fonts and motion utilities`.

### Task 2: Shared parts

**Files:** Create `frontend/components/bits.tsx`, `frontend/components/bits.test.tsx`, `frontend/components/ui/popover.tsx`, `frontend/components/ui/switch.tsx`, `frontend/components/ui/tabs.tsx`.

**Interfaces (produces):** `PageHeader({ eyebrow, title, lede, actions? })`, `PageContainer({ size?: '6xl' | '7xl', children })`, `SectionTitle({ children, count?, right? })`, `Pill({ tone?: 'muted' | 'primary' | 'clean' | 'warn' | 'block', className?, children })`, `Segmented<T extends string>({ value, onChange, options, label, size? })`, `Meter({ value, tone?, className? })`, `Stat({ label, value, sub? })`, `Panel({ className?, children })`, `Estimate({ children })`, `Calc({ lines, result, label?, className? })`.

- [ ] **Step 1:** Write `bits.test.tsx`: `PageHeader` shows the eyebrow text, an `h1` with the title, the lede and the actions node; `Segmented` renders a `radiogroup` named by `label`, marks the value with `aria-checked="true"` and calls `onChange("b")` on click; `Meter` with `value={140}` has inner width `100%` and with `-5` has `0%`; `Pill tone="block"` has class `text-block`.
- [ ] **Step 2:** Port `bits.tsx` from v0 `components/deal/bits.tsx` class for class. Add `PageContainer`: `<div className={cn('mx-auto flex flex-col gap-8', size === '6xl' ? 'max-w-6xl' : 'max-w-7xl')}>`, default `'7xl'`.
- [ ] **Step 3:** Copy v0's `ui/popover.tsx`, `ui/switch.tsx`, `ui/tabs.tsx` unchanged (same Base UI kit the app uses).
- [ ] **Step 4:** Commit: `Studio console: shared page parts`.

### Task 3: Sidebar frame replaces the top bar

**Files:**
- Create `frontend/components/SidebarFrame.tsx` (+ test), `frontend/components/ConsoleSidebar.tsx` (+ test)
- Delete `TopBar.tsx`, `TopBar.test.tsx`, `ConsoleTopBar.tsx`, `ConsoleTopBar.test.tsx`
- Modify `Sidebar.tsx`, `OrgSwitcher.tsx`, `frontend/lib/workspaces.ts`, `frontend/app/(console)/layout.tsx`

**Interfaces (produces):**
- `SidebarFrame({ orgs: Organization[], currentOrgId: string | null, pending?: boolean })`, client. Renders `<aside>` (desktop) and `<header>` (below `lg`) as a fragment. `pending` is the Suspense fallback: nav with nothing current, Analyzer disabled, no drawer, no pathname read.
- `ConsoleSidebar()`, async server component: `ConsoleTopBar`'s fetch and error handling unchanged, returns `<SidebarFrame orgs currentOrgId />`.
- `OrgSwitcher` gains `compact?: boolean`.

- [ ] **Step 1:** Move `TopBar.test.tsx` to `SidebarFrame.test.tsx` and `ConsoleTopBar.test.tsx` to `ConsoleSidebar.test.tsx`. Keep every case; scope text queries to the desktop sidebar with `within(screen.getByRole('complementary'))`, because the name also appears in the narrow header. The fallback case becomes `<SidebarFrame orgs={[]} currentOrgId={null} pending />`. Add: the sidebar holds a "Workspaces" label and six links; the header holds a button named "Open Live URL Analyzer" that opens the same single drawer.
- [ ] **Step 2:** `workspaces.ts`: icons become v0's (`Handshake`, `Radio`, `Clapperboard`, `Archive`, `Users`, `Settings2`). Hrefs and labels unchanged.
- [ ] **Step 3:** `Sidebar.tsx`: `SidebarNav` returns only the `<nav aria-label="Workspaces">` with v0's classes (app-shell lines 65–86): the label, the links, the cobalt mark on the current one, the existing spinner. `Sidebar.test.tsx` must still pass unchanged.
- [ ] **Step 4:** `OrgSwitcher.tsx`: trigger restyled as v0's card (initials tile, "Organization" caption, truncated name, chevrons; `compact` = name's first word, `h-9`). Keep the `aria-label`, the radio items, "New organization" and the dialog.
- [ ] **Step 5:** `SidebarFrame.tsx`: `<aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar lg:flex">` with v0's brand row, `OrgSwitcher`, `pending ? <SidebarNav current={null} /> : <Sidebar />`, and at the bottom v0's Analyzer card as a `<button aria-label="Live URL Analyzer">`. Then v0's narrow `<header>` (lines 113–148) with compact switcher, icon button and nav pills. One `openScope` state and one `UrlAnalyzerDrawer`, keyed by `` `${currentOrgId ?? ''}|${pathname}` `` as today. Leave out v0's user block and toast.
- [ ] **Step 6:** `(console)/layout.tsx`: root `flex h-dvh flex-col lg:flex-row`; `<Suspense fallback={<SidebarFrame orgs={[]} currentOrgId={null} pending />}><ConsoleSidebar /></Suspense>`; `<main className="min-w-0 flex-1 overflow-y-auto px-4 py-8 md:px-8">`. Keep `OrgGate`, `RunNotice`, `ProductionRunsProvider` and their Suspense boundaries.
- [ ] **Step 7:** Commit: `Studio console: sidebar with the switcher and the Analyzer, no top bar`.

### Task 4: Page headers

**Files:** Modify the six `frontend/app/(console)/{deal-room,radar,script-to-sponsors,vault,creators,setup}/page.tsx`, `script-to-sponsors/[id]/page.tsx` (container only), `frontend/components/vault/Page.test.tsx`.

- [ ] **Step 1:** Update `vault/Page.test.tsx`: the `h1` is "Everything the group can sell beyond creator posts." and the text "Inventory Vault" is present.
- [ ] **Step 2:** In each page replace the root `<section className="flex flex-col gap-8">` with `<PageContainer>` (`size="6xl"` for Deal Room and Setup) and the inline `<header>` with `<PageHeader>`: eyebrow = the workspace label, title = v0's headline for that page (`deal-room.tsx:47`, `radar-page.tsx:39`, `scripts-page.tsx:33`, `vault-page.tsx:35`, `creators-page.tsx:34`, `setup-page.tsx:38`), lede = the page's current sentence. Buttons that sit in today's header (Radar's) go in `actions`.
- [ ] **Step 3:** `pnpm --dir frontend typecheck`, eslint on touched files. Expected: clean.
- [ ] **Step 4:** Commit: `Studio console: page headers`. Open the PR.

**Acceptance criteria (issue A)**
- [ ] Every console page is graphite-blue with a cobalt accent and Space Grotesk text.
- [ ] Prices, views and scores render in JetBrains Mono.
- [ ] At 1024px and wider: sidebar with brand tile, switcher, "Workspaces", six links with a cobalt mark on the current one, Analyzer card at the bottom; no top bar.
- [ ] Below 1024px: a header with the switcher, an Analyzer button and the workspaces as pills.
- [ ] Switching organization and the Analyzer drawer behave as before (`SidebarFrame.test.tsx`, `ConsoleSidebar.test.tsx`, `OrgSwitcher.test.tsx`).
- [ ] Each workspace page opens with label, headline and sentence (`bits.test.tsx`, `vault/Page.test.tsx`).
- [ ] The client share page and printed sheets stay light.
- [ ] Typecheck and eslint pass; no dependency or contract change.

## Rulings made while building

- `creators/page.tsx` is left out of Task 4: PR #204 (opened after this plan, merged while this was
  built) rewrites the
  lede inside the same `<header>`. The Creators header moves to the Creators screen PR (D), which
  starts from a main that has #204. Every other workspace page gets its `PageHeader` here.
- Ledes that would repeat the headline: v0's headline for Radar and Script-to-Sponsors is the
  page's current sentence, and for Vault and Setup it is the first half of it. So the lede is
  what the headline leaves out: Vault "Placements in productions, events and catalog tracks.",
  Setup "Every workspace works from these lists." (both the app's own words), Script-to-Sponsors
  v0's lede (the Before / After lines and the cast check exist), Radar v0's lede without "Every
  … in Romanian YouTube and TikTok", which the app does not claim.
- `components/radar/Page.test.tsx` and `components/production/Page.test.tsx` read the old `h1`
  and now read the eyebrow and the new headline.
