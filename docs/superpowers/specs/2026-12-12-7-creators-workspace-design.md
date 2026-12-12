# #7 Creator cards and the Creators workspace: design

**Issue:** #7 (frontend lane, S1). **Approved:** 2026-12-12 by Emanuel.

## Intent

Gate S1: on both laptops the Creators workspace shows the demo story's real paid
collaboration, and its badge opens the real post in `EvidenceViewer`. This is the first
workspace that runs on real data from the backend (#5, merged), so it also sets the pattern
for loading and error states that later workspaces copy.

## Acceptance criteria (from the issue)

- AC1: `/creators` lists the selected organization's creators from `GET /api/creators`;
  each `CreatorCard` shows the avatar, median views, engagement and severity badges.
- AC2: A click on a card opens the profile page with the metrics and the exposure timeline,
  newest first.
- AC3: On the profile of the demo creator with the real paid collaboration, the exposure is
  on the timeline and its badge opens `EvidenceViewer` on the real post.
- AC4: Once `/api/creators` returns real data, no value on these screens comes from a
  fixture: with the backend stopped the page shows an error state, not creators.
- AC5: `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: the list and profile on real data, ledger badges, evidence on click, loading,
  error and not-found states, tests.
- Non-goals: audience chips, the Verified audience badge and the audience section (Phase 2c,
  #20); adding or reindexing creators (#54); the org switcher (#53); Soft Warning depth
  (#19).
- Anti-goals: any fixture shown as live data, even as a fallback. A per-brand verdict
  ("Hard Block") shown where there is no asking brand. Colour as the only carrier of
  meaning.

## Constraints

- **Severity needs an asking brand.** Hard Block, Soft Warning and Clean are computed per
  query against the brand in a brief (`services/severity.py`, plan → Severity rules). The
  Creators workspace has no brief, `CreatorSummary` carries only `paid_exposures_count` and
  `active_cooldowns_count`, and `Exposure` carries no severity. So "severity badges" here
  are **ledger badges**: they say what is in the ledger, not whether it blocks a deal.
- `cacheComponents: true`: anything that reads the org cookie or fetches per request sits
  under `<Suspense>` and calls `io()` before the backend call, as `ConsoleTopBar` does.
- Next 16: `params` is a Promise (`PageProps<"/creators/[id]">`); `notFound()` from
  `next/navigation` inside the Suspense child.
- The backend answers 400 without `X-Org-Id` and 404 for an unknown org or creator.
- Apple HIG on the web: text contrast at least 4.5:1, targets at least 44px; run the HIG
  checker and `/impeccable audit` after the UI is in (memory rule).
- No agent code reviews (CLAUDE.md). Verify with tests and `pnpm check:fe`.

## Approaches

1. **Server components with `serverApi`, like the top bar (picked by Emanuel).** The pages
   fetch on the server under `<Suspense>`; only the badge and the evidence modal are client
   code. Matches #6, no loading flash, one place reads the org cookie.
2. Client components fetching with `api` and `useEffect`. Easier to unit-test, but
   hand-rolled loading and error state per page, a blank flash, and a second data pattern.
3. Build on `contracts/mocks` first and switch later. Dropped: the backend already serves
   real data, so this only adds the risk of mocks looking live.

Badge wording, also decided: **ledger badges, not verdicts** (Emanuel). Using Hard Block,
Soft Warning and Clean with every brand treated as a competitor was rejected because it
claims conflicts that may not exist.

## Design

### Routes and files

- `app/(console)/creators/page.tsx`: heading, then `<Suspense fallback={<CreatorListSkeleton/>}>`
  around `CreatorList` (async server component).
- `app/(console)/creators/[id]/page.tsx`: back link to `/creators`, then `<Suspense>` around
  `CreatorProfileView` (async server component). An id that is not a positive integer, or a
  404 from the backend, calls `notFound()`.
- `app/(console)/creators/[id]/not-found.tsx`: "Creator not found" with a link back.
- `components/CreatorCard.tsx`: server-safe card, the whole card is a `next/link` to
  `/creators/{id}`.
- `components/LedgerBadge.tsx` (client): one exposure's badge on the timeline; a click opens
  `EvidenceViewer`.
- `components/LoadError.tsx` (client): the error state with a Retry button
  (`router.refresh()`).
- `lib/creators.ts`: pure helpers (formatting, badge rules, timeline order), unit-tested.

### Data

- List: `unwrap(serverApi.GET("/api/creators"))`. Profile:
  `unwrap(serverApi.GET("/api/creators/{id}", { params: { path: { id } } }))`.
- Both call `io()` first. `ApiError` 404 on the profile → `notFound()`. Any other
  `ApiError` or `BackendUnreachableError` → `LoadError` with a plain message: "Can't reach
  the backend" for unreachable, "No organization selected" for the 400, otherwise
  "The backend answered with an error (status)". Never a fixture.

### CreatorCard (AC1)

- Avatar: `avatar_url` as `<img>` (arbitrary hosts, as in `EvidenceViewer`), else initials
  on a muted circle.
- Name, entity name, and a "Watchlist" tag when `is_roster` is false.
- Median views of the last 10 posts, compact (`950K`, `1.2M`), "—" when null.
- Engagement: `comments_to_views` as a percentage with one decimal ("2.1% comments per
  view"), "—" when null.
- Ledger badges (not clickable: the card has no exposures, the card click opens the
  profile):
  - `active_cooldowns_count > 0` → red "N active cooldown(s)".
  - `paid_exposures_count > 0` → grey "N paid post(s)".
  - `paid_exposures_count == 0` → green "No paid posts".
  - Each badge has an icon and text, so colour is never the only signal.
- The list shows "Roster" and "Watchlist" as two sections (the backend already sorts roster
  first); an org with no creators shows an empty state that names Setup (link comes with
  #54).

### Profile (AC2, AC3)

- Header: avatar, name, entity, roster or watchlist, links to the YouTube and TikTok
  handles.
- Metrics: median views (last 10), engagement, posts per week, content items indexed.
- Active cooldowns: brand, category, ends on, days left. Hidden when empty.
- Exposure timeline, newest first (sorted again in `lib/creators.ts` by `posted_at`, then
  `id`, so the AC does not hang on the backend's order): date, brand, category, platform,
  matched text, and a `LedgerBadge`.
- `LedgerBadge` tone and label, from the exposure and the profile's cooldowns:
  - `paid_ad` whose `id` is some cooldown's `exposure_id` → red, "Paid ad · cooldown,
    N days left".
  - other `paid_ad` → grey, "Paid ad · cooldown over".
  - `organic_visual`, `audio_mention`, `safety_risk` → yellow, the exposure type label.
- A click opens `EvidenceViewer` on that exposure: the real post (YouTube embed from the
  second, or the TikTok cover) with the link to the original.

### EvidenceViewer change

`EvidenceViewer` takes `label: string` (the dialog description) instead of
`severity: Severity`. `SeverityBadge` passes `SEVERITY_META[severity].label`, so its
behaviour and tests stay as they are; `LedgerBadge` passes its ledger label.

### Loading and errors (AC4)

- Skeletons in the Suspense fallbacks: a grid of card shapes, a profile header with a
  metrics row.
- With the backend stopped: `/creators` and `/creators/{id}` show `LoadError`, no cards, no
  numbers. Checked by a test with `serverApi.GET` rejecting with `TypeError`, and by hand
  with the backend stopped.

## Verification

- Vitest: `lib/creators.ts` (formatting, badge rules, ordering); `CreatorCard`;
  `CreatorList` and `CreatorProfileView` with `serverApi` mocked (data, 404, unreachable,
  400); `LedgerBadge` opening `EvidenceViewer`; existing `SeverityBadge` and
  `EvidenceViewer` tests updated for `label`.
- By hand on real data (`pnpm dev`): the demo creator's card, its profile, the paid
  exposure on the timeline, the badge opening the real post; then stop the backend and
  reload both pages.
- `pnpm check:fe`, HIG checker, `/impeccable audit`.

## Left to the builder

Exact spacing and type scale within the existing dark theme; skeleton shapes; the icons per
badge (from `lucide-react`, matching `SEVERITY_META`).
