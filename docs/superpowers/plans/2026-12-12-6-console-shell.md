# #6 Console shell and evidence components Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A minimal dark console shell (sidebar with five workspace routes, top bar) plus `SeverityBadge` and `EvidenceViewer` working on labelled mock data.

**Architecture:** A `(console)` route group with one layout holding `Sidebar` and `TopBar`; five placeholder pages; `/` redirects to `/deal-room`. Evidence components are client components on shadcn Dialog and Tooltip (Base UI), driven by a component-level `Exposure` type until the backend schema exists.

**Tech Stack:** Next.js 16.5 App Router, React 19.3, Tailwind 4, shadcn base-nova on `@base-ui/react`, lucide-react, Vitest 5 + jsdom + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-12-6-console-shell-design.md`

## Global Constraints

- Text contrast ≥ 4.5:1 against its background; every click target ≥ 44px (Apple HIG).
- Severity is never colour-only: icon + label on every badge.
- Mock data is visibly labelled "Mock data"; the top bar shows "No organization" until `GET /api/orgs` exists. AC2 stays open in the PR.
- No agent code reviews (CLAUDE.md, #59): no reviewer subagents, no final whole-branch review. Verify with tests and `pnpm check:fe`.
- After each UI task: `impeccable detect --json --changed` from the repo root, fix findings that apply.
- Read the relevant guide in `frontend/node_modules/next/dist/docs/` before writing Next-specific code (route groups, `redirect`, `usePathname`).
- All commands run from `frontend/` unless stated; commits use the session's attribution trailer.

## Review Focus

1. Nested paths such as `/creators/abc` should still highlight Creators in the sidebar → test in Task 2.
2. `startSeconds` that is fractional (e.g. 83.7) must produce `start=83` (YouTube ignores non-integers) → test in Task 4.
3. An invalid or missing `postedAt` must not crash the caption; show the raw string → test in Task 4.
4. Pressing Escape or the close button closes the viewer and returns focus to the badge (Base UI default; asserted) → test in Task 5.
5. Zoom toggles back off on a second click and resets when the viewer reopens → test in Task 4.

---

### Task 1: Test tooling, dark theme, workspace list (AC1, AC6)

**Files:**
- Modify: `frontend/package.json` (dev deps), `frontend/vitest.config.ts`, `frontend/app/globals.css`, `frontend/app/layout.tsx`
- Create: `frontend/vitest.setup.ts`, `frontend/lib/workspaces.ts`, `frontend/lib/workspaces.test.ts`

**Interfaces:**
- Produces: `WORKSPACES: readonly { href: "/deal-room" | "/radar" | "/script-to-sponsors" | "/vault" | "/creators"; label: string; icon: LucideIcon }[]` and `activeWorkspace(pathname: string): string | null` (returns the matching `href`).

- [ ] **Step 1:** `pnpm add -D @testing-library/react @testing-library/user-event @testing-library/jest-dom`. Add `setupFiles: ["./vitest.setup.ts"]` to `vitest.config.ts`; `vitest.setup.ts` imports `@testing-library/jest-dom/vitest` and calls `cleanup` after each test.
- [ ] **Step 2: Write the failing test** `lib/workspaces.test.ts`:
  - `WORKSPACES.map(w => w.href)` equals `["/deal-room","/radar","/script-to-sponsors","/vault","/creators"]`; labels equal `["Deal Room","Market Radar","Script-to-Sponsors","Inventory Vault","Creators"]`.
  - `activeWorkspace("/radar")` → `"/radar"`; `activeWorkspace("/creators/abc")` → `"/creators"`; `activeWorkspace("/")` → `null`; `activeWorkspace("/radarx")` → `null`.
- [ ] **Step 3:** Run `pnpm test lib/workspaces.test.ts`. Expected: FAIL, module not found.
- [ ] **Step 4:** Implement `lib/workspaces.ts` (match = exact or `href + "/"` prefix).
- [ ] **Step 5:** Run it again. Expected: PASS.
- [ ] **Step 6:** Theme. In `globals.css` set the `.dark` tokens: background near-black, neutral greys, one blue accent for `--primary`/`--ring`; add `--severity-hard`, `--severity-soft`, `--severity-clean` (red, yellow, green) and map them in `@theme inline` as `--color-severity-*`. In `layout.tsx`: `<html className="dark ...">`, metadata `{ title: "Deal OS", description: "Commercial console" }`.
- [ ] **Step 7:** Contrast check of foreground, muted-foreground and the three severity colours against background and card: write the pairs to a JSON file in the scratchpad and run the apple-hig-expert skill's `scripts/hig_checker.py batch <file>` (`py -3` on Windows). Expected: score 100; adjust tokens until it is.
- [ ] **Step 8:** `pnpm test && pnpm typecheck && pnpm lint`. Expected: all pass. Commit `Theme, test tooling, workspace list (#6)`.

### Task 2: Shell: Sidebar, TopBar, routes, redirect (AC1, AC2 partial, AC6)

**Files:**
- Create: `frontend/components/Sidebar.tsx`, `frontend/components/Sidebar.test.tsx`, `frontend/components/TopBar.tsx`, `frontend/components/TopBar.test.tsx`, `frontend/app/(console)/layout.tsx`, `frontend/app/(console)/{deal-room,radar,script-to-sponsors,vault,creators}/page.tsx`
- Modify: `frontend/app/page.tsx` (replace boilerplate with `redirect("/deal-room")`); delete unused `public/*.svg` boilerplate only if nothing references it.

**Interfaces:**
- Consumes: `WORKSPACES`, `activeWorkspace` (Task 1).
- Produces: `Sidebar(): JSX.Element` (client, reads `usePathname`), `TopBar(props: { orgName: string | null; onAnalyzeUrl?: () => void }): JSX.Element`.

- [ ] **Step 1: Write the failing tests.** Mock `next/navigation` with `vi.mock("next/navigation", () => ({ usePathname: () => mockPath }))`.
  - `Sidebar`: renders five links with `href`s in `WORKSPACES` order; with path `/creators/abc` the Creators link has `aria-current="page"` and no other link does.
  - `TopBar`: `orgName="Global Records Group"` shows that text; `orgName={null}` shows "No organization"; the button with accessible name "Live URL Analyzer" calls `onAnalyzeUrl` once on click.
- [ ] **Step 2:** `pnpm test components/`. Expected: FAIL, modules not found.
- [ ] **Step 3:** Implement `Sidebar` (`next/link`, icon + label, `min-h-11`, active style from `activeWorkspace`) and `TopBar` (`<header>`, org name, shadcn `Button` with `Radar`-style lucide icon; button `min-h-11`).
- [ ] **Step 4:** Implement `(console)/layout.tsx`: flex row with fixed-width sidebar and a column of `TopBar orgName={null}` above `<main>{children}</main>`. Each page: `<h1>` with the workspace label and one line of placeholder copy. `app/page.tsx` calls `redirect("/deal-room")`.
- [ ] **Step 5:** `pnpm test`. Expected: PASS.
- [ ] **Step 6:** `pnpm build`. Expected: succeeds; the five routes listed in the build output.
- [ ] **Step 7:** UI check: `pnpm dev`, screenshot `/deal-room` at 1440×900 and 1920×1080 with `impeccable shot`, look at it; run `impeccable detect --json --changed` from repo root and fix applicable findings.
- [ ] **Step 8:** `pnpm typecheck && pnpm lint`; commit `Console shell with five workspace routes (#6)`.

### Task 3: Exposure type and mocks

**Files:**
- Create: `frontend/lib/exposure.ts`, `frontend/lib/exposure.mocks.ts`, `frontend/public/mock/cover.svg`

**Interfaces:**
- Produces: `Severity`, `ExposureMedia`, `Exposure` exactly as in the spec; `SEVERITY_META: Record<Severity, { label: string; tone: "hard" | "soft" | "clean"; icon: LucideIcon; description: string }>`; `youtubeEmbedUrl(videoId: string, startSeconds: number): string`; `formatPostedAt(iso: string): string`; `MOCK_EXPOSURES: Exposure[]` (one per severity; at least one YouTube with `startSeconds: 83.7`, one image with `src: "/mock/cover.svg"`).

- [ ] **Step 1: Write the failing test** `lib/exposure.test.ts`:
  - `SEVERITY_META.hard_block.label` = "Hard Block", `.soft_warning.label` = "Soft Warning", `.clean.label` = "Clean", `.prior_partner.label` = "Prior partner"; tones hard/soft/clean/clean.
  - `youtubeEmbedUrl("abc123", 83.7)` = `"https://www.youtube-nocookie.com/embed/abc123?start=83&autoplay=1"`; negative start → `start=0`.
  - `formatPostedAt("2026-11-03")` = `"3 Nov 2026"`; `formatPostedAt("not a date")` = `"not a date"`.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Implement. Descriptions: hard_block "Paid post for a competitor, still inside the cooldown"; soft_warning "Organic mention of a competitor"; clean "No competitor exposure found"; prior_partner "Has worked with this brand before". `formatPostedAt` uses `Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })`. `cover.svg`: a plain abstract placeholder, no logos.
- [ ] **Step 4:** Run it. Expected: PASS. Commit `Exposure type, severity meta and mocks (#6)`.

### Task 4: EvidenceViewer (AC3, AC4)

**Files:**
- Create: `frontend/components/ui/dialog.tsx` (`pnpm dlx shadcn@latest add dialog`), `frontend/components/EvidenceViewer.tsx`, `frontend/components/EvidenceViewer.test.tsx`

**Interfaces:**
- Consumes: `Exposure`, `youtubeEmbedUrl`, `formatPostedAt` (Task 3).
- Produces: `EvidenceViewer(props: { exposure: Exposure; open: boolean; onOpenChange: (open: boolean) => void }): JSX.Element`.

- [ ] **Step 1: Write the failing tests** (render with `open`):
  - YouTube mock: an `iframe` with `title` "Evidence video" and `src` = `youtubeEmbedUrl(id, 83.7)` (contains `start=83`).
  - Image mock: an `img` with the mock's `alt`; the zoom button has `aria-pressed="false"`, after one click `"true"`, after a second click `"false"`; re-rendering with `open` false then true resets it to `"false"`.
  - Caption: shows brand, exposure type, `formatPostedAt(postedAt)` and matched text; link named "Open original post" has `href` = exposure url, `target="_blank"`, `rel="noopener noreferrer"`.
  - Invalid `postedAt: "unknown"` renders "unknown" without throwing.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement on shadcn `Dialog`. Zoom state lives in `ZoomableImage` and needs no reset effect: the dialog unmounts its content when closed (and `key={exposure.id}` remounts on exposure change), so zoom always starts off. Zoom uses `transform: scale(2)` with `transform-origin` from the click position relative to the `<img>` (`zoomOrigin`, clamped to 0-100%); keyboard clicks (`detail === 0`) zoom from the centre. Dialog title = brand + severity label; the video frame keeps 16:9.
- [ ] **Step 4:** Run. Expected: PASS. Commit `EvidenceViewer with video, zoomable image and caption (#6)`.

### Task 5: SeverityBadge and /dev/evidence (AC5, AC3, AC4 on screen)

**Files:**
- Create: `frontend/components/ui/tooltip.tsx` (`pnpm dlx shadcn@latest add tooltip`), `frontend/components/SeverityBadge.tsx`, `frontend/components/SeverityBadge.test.tsx`, `frontend/app/dev/evidence/page.tsx`

**Interfaces:**
- Consumes: `SEVERITY_META`, `MOCK_EXPOSURES` (Task 3), `EvidenceViewer` (Task 4).
- Produces: `SeverityBadge(props: { exposure: Exposure }): JSX.Element`.

- [ ] **Step 1: Write the failing tests:**
  - For each of the four mocks: a button whose name contains the label; it has `data-tone` = hard / soft / clean / clean.
  - Hover (`userEvent.hover`) the Hard Block badge → tooltip text "Paid post for a competitor, still inside the cooldown" appears (`findByText`).
  - Click a badge → dialog (`getByRole("dialog")`) shows that exposure's brand. Press Escape → dialog gone and the badge has focus.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement: button with icon + label, colour from `--color-severity-<tone>` (text on a 15% tint of the same colour, min-h-11), shadcn `Tooltip` showing `description`, local `open` state feeding `EvidenceViewer`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** `app/dev/evidence/page.tsx`: heading "Evidence components", visible "Mock data" label, one row per mock exposure (brand, type, badge). Inherits the root layout (not the console group).
- [ ] **Step 6:** UI check: `pnpm dev`, open `/dev/evidence`, click a YouTube badge and an image badge, screenshot both states at 1440×900; HIG checker batch for badge text on tint (≥ 4.5:1) and targets (≥ 44); `impeccable detect --json --changed`; fix findings.
- [ ] **Step 7:** Commit `SeverityBadge and mock evidence page (#6)`.

### Task 6: Finish

- [ ] **Step 1:** From repo root `pnpm check:fe`. Expected: exit 0.
- [ ] **Step 2:** Tick AC1, AC3–AC6 on the issue; leave AC2 unticked with a comment: "Top bar wired; waits on `GET /api/orgs` (backend)".
- [ ] **Step 3:** Commit the spec and this plan if not yet committed; push `fe/6-console-shell`; `gh pr create` with "Closes #6" — note: the branch is stacked on `fe/3-api-client`, so either base it on that PR or rebase onto `main` after #3 merges (`git rebase --onto origin/main fe/3-api-client`). Then `gh pr checks --watch`; merge only when all three checks are green, and only with the developer's go-ahead.
