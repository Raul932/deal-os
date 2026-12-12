# #7 Creator cards and the Creators workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/creators` and `/creators/{id}` on real data from `GET /api/creators` and `GET /api/creators/{creator_id}`, with ledger badges, evidence on click, and loading, error and not-found states.

**Architecture:** Async server components fetch with `serverApi` under `<Suspense>` after `io()`, as `ConsoleTopBar` does. Pure rules (formatting, badge tone and label, timeline order, error copy) live in `lib/creators.ts` and are unit-tested. Only the avatar, the timeline badge, the evidence modal and the Retry button are client components.

**Tech Stack:** Next.js 16.5 App Router (`cacheComponents: true`), React 19.3, Tailwind 4, shadcn on Base UI, lucide-react, openapi-fetch, Vitest 5 + jsdom + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-12-7-creators-workspace-design.md`

## Global Constraints

- Never show a fixture as live data, not even as a fallback. Every value on these screens comes from the backend response.
- No per-brand verdicts here: no "Hard Block", "Soft Warning" or "Clean" on the Creators screens. Badges are ledger badges.
- Never colour alone: every badge has an icon and a text label.
- Text contrast at least 4.5:1; every click target at least 44px (Apple HIG).
- Per-request work (cookie, fetch) sits under `<Suspense>` and calls `io()` from `next/cache` before the backend call.
- Read the relevant guide in `frontend/node_modules/next/dist/docs/` before Next-specific code (`page.md`, `dynamic-routes.md`, `not-found.md`, `functions/not-found.md`).
- No agent code reviews (CLAUDE.md): no reviewer subagents, no `/code-review`, no whole-branch review. Verify with tests and `pnpm check:fe`.
- Commands run from `frontend/` unless stated. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Generated `lib/types.ts` is never hand-edited. Types: `components["schemas"]["CreatorSummary" | "CreatorProfile" | "Cooldown" | "Exposure"]`.

## Review Focus

1. A creator that is still indexing has `null` median views and engagement: the card shows "—", never "0", "NaN" or "null%" → test in Task 1.
2. `/creators/abc`, `/creators/0` and `/creators/1.5` go to not-found without calling the backend → test in Task 5.
3. No org cookie (backend 400) shows "No organization selected", not a crash or an empty list → test in Task 1 (copy) and Task 4 (wiring).
4. A broken `avatar_url` (404 image) falls back to initials instead of a broken-image icon → test in Task 3.
5. An older `paid_ad` for a brand whose newer paid post holds the cooldown shows "cooldown over", and `days_left` 0 or 1 reads "ends today" or "1 day left" → test in Task 1.

---

### Task 1: Pure rules in `lib/creators.ts` (AC1, AC2, AC4)

**Files:**
- Create: `frontend/lib/creators.ts`, `frontend/lib/creators.test.ts`

**Interfaces:**
- Consumes: `Exposure`, `EXPOSURE_TYPE_LABEL` from `lib/exposure.ts`; `ApiError`, `BackendUnreachableError` from `lib/api.ts`; `components` from `lib/types.ts`.
- Produces:
  - `type CreatorSummary`, `type CreatorProfile`, `type Cooldown` (aliases of the generated schemas)
  - `type LedgerTone = "hard" | "soft" | "clean" | "neutral"`
  - `interface LedgerBadgeSpec { tone: LedgerTone; label: string }`
  - `formatViews(n: number | null | undefined): string`
  - `formatEngagement(ratio: number | null | undefined): string`
  - `initials(name: string): string`
  - `cardBadges(c: Pick<CreatorSummary, "paid_exposures_count" | "active_cooldowns_count">): LedgerBadgeSpec[]`
  - `exposureBadge(e: Exposure, cooldowns: Cooldown[]): LedgerBadgeSpec`
  - `timeline(exposures: Exposure[]): Exposure[]`
  - `parseCreatorId(raw: string): number | null`
  - `loadErrorMessage(error: unknown): string`

- [x] **Step 1: Write the failing tests** in `lib/creators.test.ts`:
  - `formatViews(950000)` → `"950K"`; `formatViews(1_234_000)` → `"1.2M"`; `formatViews(812)` → `"812"`; `formatViews(null)` and `formatViews(undefined)` → `"—"`.
  - `formatEngagement(0.021)` → `"2.1%"`; `formatEngagement(0)` → `"0.0%"`; `formatEngagement(null)` → `"—"`.
  - `initials("Anda Ionescu (mock)")` → `"AI"`; `initials("tudor")` → `"T"`; `initials("  ")` → `"?"`.
  - `cardBadges({ paid_exposures_count: 0, active_cooldowns_count: 0 })` → `[{ tone: "clean", label: "No paid posts" }]`.
  - `cardBadges({ paid_exposures_count: 1, active_cooldowns_count: 1 })` → `[{ tone: "hard", label: "1 active cooldown" }, { tone: "neutral", label: "1 paid post" }]`.
  - `cardBadges({ paid_exposures_count: 3, active_cooldowns_count: 2 })` labels → `["2 active cooldowns", "3 paid posts"]`.
  - `cardBadges({ paid_exposures_count: 2, active_cooldowns_count: 0 })` → `[{ tone: "neutral", label: "2 paid posts" }]`.
  - `exposureBadge(paid id 7, [cooldown exposure_id 7, days_left 23])` → `{ tone: "hard", label: "Paid ad · cooldown, 23 days left" }`; `days_left 1` → `"Paid ad · cooldown, 1 day left"`; `days_left 0` → `"Paid ad · cooldown ends today"`.
  - `exposureBadge(paid id 5, [cooldown exposure_id 7])` → `{ tone: "neutral", label: "Paid ad · cooldown over" }`.
  - `exposureBadge(organic_visual, [])` → `{ tone: "soft", label: "Organic visual" }`; `audio_mention` → `"Audio mention"`; `safety_risk` → `"Safety risk"`, all `soft`.
  - `timeline` orders `posted_at` descending, ties by `id` descending, and does not mutate its input (check the original array order after the call).
  - `parseCreatorId("12")` → `12`; `"0"`, `"-1"`, `"1.5"`, `"abc"`, `""`, `"12abc"` → `null`.
  - `loadErrorMessage(new BackendUnreachableError(new TypeError("x")))` → `"Can't reach the backend. Start it with pnpm dev, then retry."`; `new ApiError(400, { detail: "X-Org-Id header is required" })` → `"No organization selected."`; `new ApiError(500, {})` → `"The backend answered with an error (500)."`; `new Error("x")` → `"Something went wrong loading this page."`.
- [x] **Step 2:** Run `pnpm test lib/creators.test.ts`. Expected: FAIL, module not found.
- [x] **Step 3:** Implement `lib/creators.ts`. `formatViews` uses `Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 })`. `parseCreatorId` accepts `/^[1-9]\d*$/` only. `timeline` sorts a copy.
- [x] **Step 4:** Run it again. Expected: PASS.
- [x] **Step 5:** Commit `lib/creators.ts` and `lib/creators.test.ts`: "Creators: formatting, ledger badge rules and timeline order (#7)".

### Task 2: `EvidenceViewer` takes a label; `LedgerBadge` (AC3)

**Files:**
- Modify: `frontend/components/EvidenceViewer.tsx`, `frontend/components/EvidenceViewer.test.tsx`, `frontend/components/SeverityBadge.tsx`
- Create: `frontend/components/LedgerBadge.tsx`, `frontend/components/LedgerBadge.test.tsx`, `frontend/lib/ledger-tone.ts`

**Interfaces:**
- Consumes: `LedgerBadgeSpec`, `LedgerTone` (Task 1); `exposureMedia`, `Exposure` (`lib/exposure.ts`); `preconnectYouTube` (`lib/preconnect.ts`).
- Produces:
  - `EvidenceViewerProps = { exposure: Exposure; label: string; open: boolean; onOpenChange: (open: boolean) => void }` (replaces `severity`).
  - `LEDGER_TONE: Record<LedgerTone, { classes: string; icon: LucideIcon }>` in `lib/ledger-tone.ts`. hard / soft / clean reuse the `SeverityBadge` tone classes and the icons `OctagonX` / `TriangleAlert` / `CircleCheck`; neutral is `bg-muted text-muted-foreground border-border` with `Megaphone`.
  - `LedgerBadge({ exposure, spec }: { exposure: Exposure; spec: LedgerBadgeSpec })`, a client component.

- [x] **Step 1: Update the tests first.** In `EvidenceViewer.test.tsx`, replace every `severity="…"` with `label="Hard Block"` (or `label="Clean"` where it was `clean`), and add an assertion that the dialog description shows the given `label` text. Create `LedgerBadge.test.tsx`:
  - It renders a button with the spec's label and `data-tone="hard"`.
  - A click opens the dialog with the exposure's brand as the title and the spec's label as the description, and the "Open original post" link `href` equals `exposure.post_url`.
  - The button has the `min-h-11` class (44px target).
- [x] **Step 2:** Run `pnpm test components/EvidenceViewer.test.tsx components/LedgerBadge.test.tsx`. Expected: FAIL (unknown prop `label`, module not found).
- [x] **Step 3:** In `EvidenceViewer.tsx`, swap `severity: Severity` for `label: string` and render it in `DialogDescription`. In `SeverityBadge.tsx`, pass `label={SEVERITY_META[severity].label}`.
- [x] **Step 4:** Create `lib/ledger-tone.ts` and `components/LedgerBadge.tsx`. Same shape as `SeverityBadge`: a pill button with icon and label, YouTube preconnect on hover and focus, opening `EvidenceViewer` with `label={spec.label}`. No tooltip: the label already says everything.
- [x] **Step 5:** Run `pnpm test`. Expected: all PASS, including the unchanged `SeverityBadge.test.tsx`.
- [x] **Step 6:** Commit: "EvidenceViewer takes a label; LedgerBadge for the creator timeline (#7)".

### Task 3: `CreatorCard` and `CreatorAvatar` (AC1)

**Files:**
- Create: `frontend/components/CreatorAvatar.tsx`, `frontend/components/CreatorCard.tsx`, `frontend/components/CreatorCard.test.tsx`

**Interfaces:**
- Consumes: `CreatorSummary`, `cardBadges`, `formatViews`, `formatEngagement`, `initials` (Task 1); `LEDGER_TONE` (Task 2).
- Produces:
  - `CreatorAvatar({ name, src, size }: { name: string; src: string | null | undefined; size: "md" | "lg" })`, a client component. It shows initials when `src` is empty or the image fires `onError`.
  - `CreatorCard({ creator }: { creator: CreatorSummary })`, server-safe. The whole card is a `next/link` to `/creators/{id}`.

- [x] **Step 1: Write the failing tests** in `CreatorCard.test.tsx`, built from a `CreatorSummary` literal:
  - The link `href` is `/creators/1`, and its accessible name contains the creator's name.
  - It shows `"950K"` and `"2.1%"` with their captions "median views, last 10" and "comments per view".
  - With `paid_exposures_count: 1, active_cooldowns_count: 1` it shows "1 active cooldown" and "1 paid post"; with both 0 it shows "No paid posts".
  - `is_roster: false` shows a "Watchlist" tag; `true` shows none.
  - Null metrics show "—" twice.
  - `avatar_url: null` shows "AI"; with a URL an `img` with `alt=""` renders, and `fireEvent.error(img)` replaces it with "AI".
- [x] **Step 2:** Run `pnpm test components/CreatorCard.test.tsx`. Expected: FAIL, module not found.
- [x] **Step 3:** Implement both components. The card badges are non-interactive `<span>`s using `LEDGER_TONE` (icon and label). Use the `<img>` with the `eslint-disable-next-line @next/next/no-img-element` comment, as in `EvidenceViewer`.
- [x] **Step 4:** Run it again. Expected: PASS.
- [x] **Step 5:** Commit: "CreatorCard with ledger badges (#7)".

### Task 4: The `/creators` list, `LoadError` and the skeleton (AC1, AC4)

**Files:**
- Create: `frontend/components/LoadError.tsx`, `frontend/components/CreatorList.tsx`, `frontend/components/CreatorList.test.tsx`, `frontend/components/CreatorSkeletons.tsx`
- Modify: `frontend/app/(console)/creators/page.tsx`

**Interfaces:**
- Consumes: `serverApi` (`lib/api.server.ts`); `unwrap` (`lib/api.ts`); `loadErrorMessage` (Task 1); `CreatorCard` (Task 3).
- Produces:
  - `LoadError({ message }: { message: string })`, a client component. It renders `role="alert"` with the message and a "Retry" button that calls `useRouter().refresh()`.
  - `CreatorList(): Promise<JSX.Element>`, an async server component.
  - `CreatorListSkeleton()` and `CreatorProfileSkeleton()` in `CreatorSkeletons.tsx`.

- [x] **Step 1: Write the failing tests** in `CreatorList.test.tsx`. Mock `@/lib/api.server`, `next/cache` (`io`) and `next/navigation` (`useRouter` → `{ refresh }`), as `ConsoleTopBar.test.tsx` does:
  - With two roster creators and one watchlist creator, `render(await CreatorList())` shows headings "Roster" and "Watchlist", with three links to `/creators/{id}`. `get` was called with `"/api/creators"`, after `io` (order check).
  - With only roster creators, there is no "Watchlist" heading.
  - With `[]`, it shows "No creators yet", and the text mentions Setup.
  - `get` rejecting with `TypeError("fetch failed")` → alert "Can't reach the backend. Start it with pnpm dev, then retry." and no links. Clicking "Retry" calls `refresh`.
  - `get` resolving `{ error: { detail: "X-Org-Id header is required" }, response: { ok: false, status: 400 } }` → "No organization selected."
- [x] **Step 2:** Run `pnpm test components/CreatorList.test.tsx`. Expected: FAIL, module not found.
- [x] **Step 3:** Implement `LoadError`, `CreatorSkeletons` and `CreatorList`. `CreatorList` catches only the `unwrap` call and returns `<LoadError message={loadErrorMessage(e)} />`. Cards sit in a responsive grid (`grid-cols-[repeat(auto-fill,minmax(18rem,1fr))]`). Rewrite `creators/page.tsx`: an `h1` "Creators", a one-line description, then `<Suspense fallback={<CreatorListSkeleton />}><CreatorList /></Suspense>`.
- [x] **Step 4:** Run `pnpm test`. Expected: all PASS.
- [x] **Step 5:** Commit: "Creators list on GET /api/creators with error and empty states (#7)".

### Task 5: The profile page `/creators/[id]` (AC2, AC3, AC4)

**Files:**
- Create: `frontend/components/CreatorProfileView.tsx`, `frontend/components/CreatorProfileView.test.tsx`, `frontend/app/(console)/creators/[id]/page.tsx`, `frontend/app/(console)/creators/[id]/not-found.tsx`

**Interfaces:**
- Consumes: Tasks 1 to 4 (`parseCreatorId`, `timeline`, `exposureBadge`, `formatViews`, `formatEngagement`, `loadErrorMessage`, `CreatorAvatar`, `LedgerBadge`, `LoadError`, `CreatorProfileSkeleton`); `formatPostedAt`, `EXPOSURE_TYPE_LABEL` (`lib/exposure.ts`); `notFound` from `next/navigation`.
- Produces: `CreatorProfileView({ params }: { params: Promise<{ id: string }> }): Promise<JSX.Element>`. The page passes `props.params` (typed `PageProps<"/creators/[id]">`) straight through, so reading the runtime param happens inside Suspense.

- [x] **Step 1: Write the failing tests** in `CreatorProfileView.test.tsx`. Mocks as in Task 4, plus `notFound` mocked to throw `new Error("NEXT_NOT_FOUND")`. The profile literal has a `paid_ad` (id 7, YouTube, posted 2026-11-02), an older `paid_ad` for the same brand (id 3, 2026-08-01), an `organic_visual` (id 9, 2026-11-20), and a cooldown with `exposure_id: 7, days_left: 23`:
  - `get` called with `"/api/creators/{creator_id}"` and `{ params: { path: { creator_id: 12 } } }` for `id "12"`.
  - The header shows the name and entity. Metrics show median views, engagement, posts per week ("3.5") and content items ("48").
  - The cooldown section lists the brand with "23 days left". With `cooldowns: []` the section heading is absent.
  - The timeline rows are in the order 9, 7, 3 (check the dates in document order). Their badges read "Organic visual", "Paid ad · cooldown, 23 days left" and "Paid ad · cooldown over".
  - Clicking the paid badge opens the dialog, and its "Open original post" link points to exposure 7's `post_url`.
  - `id "abc"` and `id "0"` reject with `NEXT_NOT_FOUND`, and `get` is not called.
  - A backend 404 rejects with `NEXT_NOT_FOUND`.
  - `TypeError` → the alert "Can't reach the backend…", and no metrics are rendered.
  - With `exposures: []` it shows "No brand exposures in the ledger."
- [x] **Step 2:** Run `pnpm test components/CreatorProfileView.test.tsx`. Expected: FAIL, module not found.
- [x] **Step 3:** Implement `CreatorProfileView`: `await params` → `parseCreatorId` (null → `notFound()`) → `io()` → `unwrap(serverApi.GET(...))`. On an `ApiError` with status 404, call `notFound()` outside the `catch`. Any other error renders `LoadError`. Sections in order: header (avatar `lg`, name, entity, Roster or Watchlist, YouTube and TikTok handle links in new tabs), Metrics (a `dl`), Active cooldowns, Exposure timeline (an `ol`: date via `formatPostedAt`, brand, category, platform, matched text in quotes, `LedgerBadge` with `exposureBadge(e, profile.cooldowns)`).
- [x] **Step 4:** Create `[id]/page.tsx`: a back link "← Creators" (at least 44px) and `<Suspense fallback={<CreatorProfileSkeleton />}><CreatorProfileView params={props.params} /></Suspense>`. Create `[id]/not-found.tsx`: "Creator not found" and a link back to `/creators`.
- [x] **Step 5:** Run `pnpm test`. Expected: all PASS.
- [x] **Step 6:** Commit: "Creator profile with metrics, cooldowns and the exposure timeline (#7)".

### Task 6: Verify on real data and close out (AC1–AC5)

**Files:**
- Modify: this plan (ticks, plus any change the work forced)

- [x] **Step 1:** From the repo root, run `pnpm check:fe`. Expected: lint, typecheck, tests and build all green. The build also proves the Suspense and `io()` placement passes `cacheComponents` prerendering.
- [ ] **Step 2 (partly open, see Changes during execution):** `pnpm dev` from the root, with `data/` pulled (`pnpm data:pull` if missing) and the org cookie set through `/dev`. Open `/creators`: the demo creators are listed with real metrics, and the demo creator with the real paid collab shows "1 active cooldown" or "N paid posts". Open its profile: the paid exposure is on the timeline, and its badge opens `EvidenceViewer` on the real post (YouTube from the second, or the TikTok cover), with "Open original post" going to the real URL. (AC1–AC3)
- [x] **Step 3:** Stop the backend and reload `/creators` and `/creators/{id}`. Expected: the error state with Retry, and no cards or numbers. Start it again and click Retry: the data comes back. (AC4)
- [x] **Step 4:** Contrast check of the neutral badge (`muted-foreground` on the `muted` badge background over `card`), the badge tones on `card`, and the skeleton text. Write the pairs to a JSON file in the scratchpad and run the apple-hig-expert `hig_checker.py batch` (`py -3`). Expected: score 100. Then run `/impeccable audit` on the two screens, fix what applies, and re-run `pnpm check:fe`.
- [ ] **Step 5:** Tick the acceptance criteria on issue #7 (`gh issue edit 7 --body-file …`) and in this plan. Commit any fixes with the plan file. Push `fe/7-creators-workspace` (fetch first: Raul's pipeline may have pushed). Run `gh pr create` with "Closes #7", the spec and plan paths, and the ticked ACs. Then `gh pr checks --watch`; fix anything red, then stop. Do not merge.

## Changes during execution

- **Sidebar streams its highlight (Task 5).** `next build` refused to prerender `/creators/[id]`
  because `Sidebar` calls `usePathname()` outside `<Suspense>`, which is runtime data on a
  dynamic route. `components/Sidebar.tsx` now exports a presentational `SidebarNav({ current })`,
  and `app/(console)/layout.tsx` wraps `<Sidebar />` in `<Suspense fallback={<SidebarNav current={null} />}>`.
  Test: `Sidebar.test.tsx` "renders the links with none current while the path streams in".
- **Back link shared (Task 5).** `app/(console)/creators/[id]/back-link.tsx` is used by both the
  page and `not-found.tsx`.
- **Section count outside the heading (Task 4).** The "Roster" / "Watchlist" headings carry no
  count in their accessible name; the count sits beside them.
- **Real-data check (Task 6, Step 2), partly open.** No `data-snapshot` release exists yet, and
  the local database has the 27 seeded creators without content or ledger rows. Checked on the
  real backend: all 27 creators listed, a profile with "—" metrics and "No brand exposures in
  the ledger.", an unknown id shows "Creator not found", no org cookie shows "No organization
  selected.", and with the backend stopped both pages show only the error with Retry (AC4).
  The demo creator's real paid exposure (AC3) waits on Raul's `pnpm data:push`.
