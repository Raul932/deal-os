# Issue #143 · Future Stars tab on Market Radar — short design

**Why:** Emanuel demos Future Stars soon. Discovery (#134) already stores real prospects, so the
tab shows real data. Scoring and the brand-safety rating are later issues: the tab says
"coming next" and shows no made-up numbers (CLAUDE.md: never present mock data as live).

**Approaches:** (A, picked) tabs as links on `?tab=future-stars`, read by an async server
component inside the page's Suspense: Campaigns stays untouched, a tab is shareable, no client
state. (B) a client tab component with `useSearchParams`: same result, more client code.
(C) a separate `/radar/future-stars` route: breaks "one Market Radar page".

**Design (approved by Emanuel in chat):**
- Header unchanged (Market Radar, Scan now). Under it, a tab list: Campaigns, Future Stars
  (links, `aria-current="page"` on the active one, 44px targets).
- Future Stars tab: one line on what it is, a Discover button (POST discover, shows a summary
  and the notes, refreshes), a filter `All (n) · Shortlisted (m)` (`&filter=shortlisted`),
  and the line "Ranking and brand-safety check: coming next."
- One card per prospect, in API order (most found-via links first): name, platform, handle
  linking to the profile, followers ("42.1k followers", "Followers hidden" when null), a
  Shortlisted badge with its note, and each found-via link (`#romania`, `"vlog romania"`,
  `YouTube trending`) opening its post in a new tab. Actions: Shortlist (dialog with an
  optional note) and Dismiss, each refreshing the list.
- Empty state: "No prospects yet. Run Discover to search TikTok and YouTube."
- Load failure: the shared `LoadError`.

**Non-goals:** scores, safety ratings, sorting controls, un-dismiss.
