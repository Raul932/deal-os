# #21 Script-to-Sponsors and Radar screens on mocks: design

**Issue:** #21 (frontend lane, Draft preparation, H9–H10). **Approved:** 2026-12-12 by Emanuel.

## Intent

The draft review shows the whole product story. Inbound runs live on real data; Production and
Market Radar are shown as clickable screens on the backend's fixture data and say so on screen.
These screens are the start of the real Phase 3 and Phase 4 workspaces, so nothing is thrown
away: they read through the stub endpoints that Dev 1 replaces with real ones.

Picked over #20 and #54 because it needs nothing that is not merged: #54 builds on #53 (not done)
and #20's Tier 2 waits on backend #18.

## Acceptance criteria (from the issue)

- AC1: `BudgetRecoveryBar` takes a budget and the approved slot values and shows
  "Budget €X → €Y covered by N approved slots (Z%)".
- AC2: `/script-to-sponsors` shows the production-analysis fixture: the Budget Recovery Bar, the
  scene list with slot cards and one Before / After.
- AC3: `/radar` shows the radar fixture: campaign cards and opportunity cards.
- AC4: Both screens carry a visible "Mock data" label on the screen itself.
- AC5: Both screens fetch through the backend stub endpoints (`GET /api/productions/{id}`,
  `GET /api/radar/campaigns`, `GET /api/radar/opportunities`), so Phases 3 and 4 switch them to
  real data without new fetch code.
- AC6: `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: the two read-only screens, `BudgetRecoveryBar`, slot cards, Before / After, campaign
  and opportunity cards, the mock label, tests.
- Non-goals (Phases 3 and 4): script intake, approve / reject / price edit, Publish to Vault,
  preview generation, the internal-slots side panel, Vault, Scan now, Build counter-campaign,
  the pitch modal, the cooldown list. None of these appear as buttons, not even disabled.
- Anti-goals: a screen that could pass for live data (no label, or the label only in a
  tooltip). Fixture JSON imported into the page instead of fetched. A euro figure computed any
  way other than summing backend values in cents.

## Constraints (what the code says today)

- The stubs return the fixtures for any ID and need no `X-Org-Id`; the generated types already
  cover `ProductionAnalysis`, `Campaign`, `Opportunity`.
- There is no list-productions endpoint. The draft page loads production `1`.
- The data carries no "this is mock" flag (only "(mock)" in names), so the label is set per page
  and removed in Phases 3 and 4.
- Workspaces read in server components through `serverApi`, behind `await io()` and
  `<Suspense>`, with `LoadError` on failure (`CreatorList`). Next 16 with `cacheComponents`:
  read `frontend/AGENTS.md` and the bundled docs before route code.
- Euro figures: values come from the backend; the client only sums them in cents with the tested
  helpers in `lib/pricing.ts` (`toCents`, `offerTotalCents`, `formatEur`). CLAUDE.md: no other
  money arithmetic in the frontend.
- UI rules: Apple HIG sizes (44 px targets), contrast 4.5:1, never colour alone;
  `/impeccable audit` after the UI change.

## Approaches

1. **Server-rendered, like the Creators workspace (chosen).** Each page reads its data in a
   server component through `serverApi`, with a skeleton and `LoadError`. Client islands only for
   interaction (scene disclosure, evidence dialog). The results are one component taking a
   production ID, so Phase 3's intake routes to `/script-to-sponsors/<id>` with no new fetch
   code; Phase 3's approve/reject keeps a client copy of the slots seeded from the server data
   and the bar recomputes from it.
2. Client fetch with `api` after mount. Slightly easier Phase 3 updates, but unlike every other
   workspace: blank first paint and its own loading/error handling. Dropped.

Emanuel picked 1.

## Decisions

- **Budget Recovery rule (Emanuel, option A):** a slot counts as covered when its status is
  `approved`, `published`, `reserved` or `sold`; internal slots never count (they are the
  group's own assets, not sponsor money). On the fixture: €250,000 → €60,000 covered by 3
  approved slots (24%). The fixture's own `budget_recovery` (approved only: €45,000, 18%)
  disagrees; the screen uses the client rule, and the PR tells Raul so the Phase 3 backend uses
  the same rule. Percent is rounded to a whole number for display.
- **Radar layout (my call, accepted):** each campaign card holds its opportunities nested below
  it ("Wolt is running a campaign → pitch Glovo, Bolt Food"), ranked by score. An opportunity
  whose campaign is missing from the campaign list is shown in an "Other opportunities" group
  so nothing the backend returns is hidden.

## Design

### Mock label (AC4)

`MockDataBanner`: a visible pill "Mock data" plus one line "Fixture data from the backend's stub
endpoints, not live results." at the top of both screens, under the heading. Not colour alone:
the word is in the pill. Phases 3 and 4 delete the one line that renders it.

### `/script-to-sponsors` (AC1, AC2, AC5)

- `page.tsx`: heading, description, `MockDataBanner`, then `<Suspense fallback={skeleton}>`
  around `<ProductionResults productionId={1} />`.
- `ProductionResults` (server): `await io()`, `GET /api/productions/{production_id}`; on error
  `LoadError`. Renders the production header (title, type, owner entity, cast names), the
  `BudgetRecoveryBar`, then the scene list.
- `BudgetRecoveryBar({ budgetEur, coveredValuesEur })`: the sentence from AC1 and a progress bar
  (`role="progressbar"`, `aria-valuenow`), sticky at the top of the results. Covered sum in
  cents via `offerTotalCents`; percent capped at 100 for the bar width, the text shows the real
  number. "1 approved slot" singular. Budget 0 → 0%.
- Scene list: one disclosure (`<details>`/`<summary>`, 44 px summary) per scene, in scene order:
  number, heading, slot count and scene value; the scene text inside. A scene with
  `safety_flag` shows "Unsafe scene" with its reason (icon + text) and no slot cards.
  Scenes with slots open by default.
- Slot card: category, integration level, character, Narrative Fit "9/10" with its reason,
  value in euros, status label, source lines quoted, suggested brands as chips (affinity marked
  with an icon and the word "Affinity"), blocked brands with their reason and an "Evidence"
  button opening `EvidenceViewer` when the blocked brand has an exposure.
- Before / After: on any slot with a `rewrite`, three columns Original / Subtle / Hero (stacked
  on narrow screens); words that differ from the original are highlighted (`<mark>`), computed
  by a word-level LCS diff in `lib/`. The fixture has one (slot 7).
- Internal slots are not shown (Phase 3, side panel).

### `/radar` (AC3, AC5)

- `page.tsx`: heading, description, `MockDataBanner`, `<Suspense>` around `<RadarFeed />`.
- `RadarFeed` (server): `await io()`, both GETs in parallel; either failing shows `LoadError`.
- Campaign card: brand, category, date range, creator avatars with names (roster creators
  marked "Roster"), total views, estimated spend labelled "estimate", angle summary, key messages
  as chips, evidence posts as buttons opening `EvidenceViewer` (label "Paid ad" etc. from
  `EXPOSURE_TYPE_LABEL`).
- Opportunity card (nested under its campaign, highest score first): competitor brand, "Active"
  or "Not advertising now", budget tier, score as a percentage, why now, estimated budget
  labelled "estimate".
- Empty lists: "No campaigns found yet." (real data in Phase 4 can be empty).

## Testing

- Unit (vitest): covered-slot rule and the bar figures (fixture → €60,000, 3, 24%; singular; 0
  budget), word diff, grouping opportunities under campaigns (orphans, sort by score).
- Components (Testing Library, `serverApi` mocked as in `CreatorList.test.tsx`):
  `ProductionResults` renders the fixture's bar sentence, unsafe scene 5, slot 7's Before /
  After, the Pepsi evidence button, calls `io()` before GET with `production_id: 1`, and a 500
  renders `LoadError`. `RadarFeed` renders Wolt with Glovo and Bolt Food nested, the estimate
  labels, and `LoadError` when one GET fails. Both pages show "Mock data".
- By hand, with `pnpm dev`: both screens on the running backend's stub endpoints, then
  `/impeccable audit`. `pnpm check:fe`.

## Left to the builder

File names inside `components/production/` and `components/radar/`, skeleton shapes, icons,
exact card layout and colours within the existing design tokens.
