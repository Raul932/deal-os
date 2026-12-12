# Future Stars tab Implementation Plan

**Goal:** the Future Stars tab of #143 on real prospects. **Spec:** `docs/superpowers/specs/2026-12-12-143-future-stars-tab-design.md`.
Checks: `pnpm --dir frontend test <files>`, `eslint` on touched files, `pnpm --dir frontend typecheck`. No `next build`.

1. **`lib/prospects.ts`** (AC 2, 3): types from `components["schemas"]`; `formatFollowers(n: number | null): string`
   ("950 followers", "42.1k followers", "1.2M followers", "Followers hidden"); `reasonLabel(r): string`
   (`#romania`, `"vlog romania"`, `YouTube trending`); `profileUrl(p): string | null` (TikTok handle,
   YouTube handle, else channel id); `discoverySummary(d): string` ("3 new, 10 seen again, 2 already tracked").
   Test: `lib/prospects.test.ts`.
2. **`DiscoverButton.tsx`** (AC 3): like `ScanButton`, POST `/api/radar/future-stars/discover`, summary + notes
   list, `router.refresh()`. Test: posts once, shows summary and each note, refreshes; shows the error.
3. **`ProspectActions.tsx`** (AC 4): Shortlist opens a dialog with an optional note (Save → POST shortlist
   with `{note}` or `{note: null}`), Dismiss → POST dismiss; both refresh; errors shown. Hidden Shortlist
   button when already shortlisted. Test file `ProspectActions.test.tsx`.
4. **`FutureStars.tsx` + `ProspectCard.tsx`** (AC 2, 4, 5): async server, `io()` then GET prospects;
   filter, counts, coming-next line, empty state, `LoadError`. Test `FutureStars.test.tsx` with the
   `star_prospects` mock as API answer (test input only).
5. **`RadarTabs.tsx` + page** (AC 1): page passes `searchParams` to `<Suspense><RadarTabs/></Suspense>`;
   tab links with `aria-current`. Tests: `Page.test.tsx` (tabs, Scan now still in header),
   `RadarTabs.test.tsx` (default Campaigns renders `RadarFeed`, `?tab=future-stars` renders FutureStars).
6. **Real data + audit** (AC 2, 6): run the app on the #134 backend, open the tab, Discover/Shortlist/Dismiss
   once; `/impeccable audit`; fix or list findings; PR.
