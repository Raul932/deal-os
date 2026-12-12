# #13 Offer view (Tier 1) and client-side pricing: design

**Issue:** #13 (frontend lane, S2). **Approach picked:** 2026-12-12 by Emanuel (option 1,
exact port on integer cents).

## Intent

Second half of the thin Deal Room for Gate S2. A brief run lands on `/offers/{id}`; this issue
replaces the placeholder there with the priced Tier 1 offer. A salesperson can adjust it live
in front of the client: toggle a creator in or out, slide a creator's CPM, and watch the
totals move instantly. The client figures must equal the backend's to the cent (AC-05),
because the demo claims that every euro on screen is computed, not guessed.

## Acceptance criteria (from the issue)

- AC1: `/offers/[id]` shows the Tier 1 creators from `GET /api/offers/{id}` as cards with their
  badges; a click on a badge opens `EvidenceViewer` on that exposure; a hard-blocked creator
  is shown as blocked and is not in the total.
- AC2: The include toggle and the CPM slider on a card change that creator's price and the
  totals panel without a network request.
- AC3 (AC-05): on the demo-story offer the client total equals the backend total to the cent,
  at the defaults and after a creator is toggled off and on again.
- AC4: `lib/pricing.ts` gives the same results as `backend/tests/test_pricing.py` on the same
  3 hand-calculated cases.
- AC5: A slider change recomputes the totals in under 100 ms, measured in the browser.
- AC6: The totals panel stays visible while the card grid scrolls; `RunProgress` shows while
  the run is going.

## Goals, non-goals, anti-goals

- Goals: the offer page (server fetch, loading, error, not-found), Tier 1 cards with badges
  and evidence, include toggle, CPM slider, a "Blocked and excluded" section, a sticky totals
  panel, and `lib/pricing.ts` as an exact port of the creator-price and total formulas.
- Non-goals: saving edits (no endpoint exists; a reload resets to the backend's offer); Tier 2
  and the tier toggle (#20); audience chips (#20); concepts, share view and PDF (#44); slot
  and owned-event pricing on the client (Tier 2, #20); tier and config lookups on the client
  (the offer already carries each creator's CPM).
- Anti-goals: a client total that drifts from the backend's by a cent; a blocked creator that
  can be toggled into the total; a slider that fires a request; edited figures that look
  saved when they are not.

## Constraints

- Offer shape (`backend/app/models/schemas.py`, `assemble_offer` in
  `backend/app/graphs/inbound.py`): `tier1.creators` holds the picked creators
  (`included: true`) then the over-budget ones (`included: false`), each in rank order.
  `excluded` holds the hard-blocked creators then the brief's exclusion hits, all priced and
  `included: false`. `tier1.total_eur` is `offer_total` of the included prices. The budget is
  `parsed_brief.budget_eur`.
- Backend rounding (`backend/app/services/pricing.py`): `creator_price = cents(views / 1000 *
  cpm)`, where `cents` takes `Decimal(repr(x))` (the shortest decimal text of the float) and
  rounds half-up to 0.01. `offer_total` sums `Decimal(repr(p))` exactly, then rounds half-up.
  Float `Math.round(x * 100) / 100` gives 1.00 for 1.005, so it is not an option.
- `GET /api/offers/{id}` is org-scoped (`X-Org-Id`); 404 for an unknown or foreign offer.
- The offer only exists after the run's last SSE event, so the run's progress lives on the
  Deal Room (`BriefIntake` + `RunProgress`, #12, PR #75). This branch starts from
  `fe/12-brief-intake` and is rebased onto `main` once #75 merges.
- Reuse: `SeverityBadge` (clickable, opens `EvidenceViewer`), `CreatorAvatar`, `LoadError`,
  `serverApi` + `unwrap` + `io()` as in `CreatorProfileView`, `formatViews`, `parseCreatorId`.
- Apple HIG on the web (contrast ≥ 4.5:1, targets ≥ 44 px), then `/impeccable audit` on the
  changed UI (memory rule). No agent code reviews (CLAUDE.md).

## Approaches (client pricing)

1. **Exact port on integer cents (picked by Emanuel).** The same float multiplication as
   Python, then the shortest decimal text of the result (JS `String(x)` and Python `repr(x)`
   are both the shortest round-trip form), then half-up rounding on that text into integer
   cents. Totals are sums of integer cents. No dependency; identical results by construction.
2. A decimal library (`big.js`): same results, one more dependency for ~20 lines of logic.
3. Float `Math.round`: fails AC-05 on half-cent cases. Ruled out.

## Design

**`lib/pricing.ts`** (pure, unit-tested):

- `toCents(x: number): number`: integer cents, half-up on the shortest decimal text of `x`.
  Handles plain (`15432.0875`) and exponent (`1e-7`, `1.5e+21`) forms, and negatives for
  completeness. `centsToEur(c) = c / 100` for display.
- `creatorPriceCents(medianViews10, cpmEur) = toCents(medianViews10 / 1000 * cpmEur)`: same
  operation order as Python, so the same float.
- `offerTotalCents(prices: number[])`: the sum of `toCents(p)` for euro prices already
  rounded by the backend (exact, as `Decimal(repr(p))` is).
- `formatEur(cents)`: `Intl.NumberFormat` with `EUR`, 2 decimals, display only.
- Tests: the 3 `test_creator_price_by_tier` cases (30 000 × 8 = 240.00, 85 000 × 10 =
  850.00, 600 000 × 14 = 8 400.00), the own-CPM case (1 234 567 × 12.5 = 15 432.09), the
  `cents` cases (0.125, 2.675, 1.005, 0.285, 10.075), and `offer_total([850, 15432.09,
  36000]) = 52 282.09`. Plus a fixture check: `offerTotalCents` of the included prices in
  `contracts/mocks/offer.json` equals its `tier1.total_eur`.

**Offer state in `lib/offer-state.ts`** (pure, unit-tested; a reducer):

- State per creator: `{ included, cpmEur }`, seeded from the offer. Price is derived:
  `creatorPriceCents(views, cpmEur)`. When `cpmEur` equals the offer's CPM the derived price
  is the backend's `price_eur` (asserted in tests on the fixture).
- Actions: `toggle(id)`, `setCpm(id, cpm)`, `resetCpm(id)`, `resetAll()`.
- Selectors: `totals(state)` → `{ totalCents, includedCount, budgetCents | null,
  remainingCents }`; `isEdited(state)` (any toggle or CPM differs from the offer).
- Blocked creators are not in the state: they can never be included. "Blocked" is decided
  by `severity === "hard_block"` or membership in `excluded`, whichever list the creator is
  in: the real backend puts hard blocks in `excluded`, and `contracts/mocks/offer.json` has
  none in `tier1.creators` (its hard block, Anda Ionescu, is in `excluded`); a hard block inside Tier 1 is still handled. Both land in the "Blocked
  and excluded" section.

**Route `app/(console)/offers/[id]/page.tsx`.** Server component like the creator profile:
`parseCreatorId` → `notFound()` on a bad id, `<Suspense>` with an offer skeleton, then
`OfferView` (server) fetches with `serverApi.GET("/api/offers/{offer_id}")` after `io()`.
404 → `notFound()` (a `not-found.tsx` with a link back to the Deal Room); unreachable or
other errors → `LoadError` with Retry. Hands the offer to the client `OfferEditor`.

**Layout (`components/OfferEditor.tsx`, client).** Two columns on wide screens: the card grid
on the left; the totals panel on the right, `sticky top-*` so it stays visible while the
grid scrolls (AC6). On narrow screens the panel becomes a sticky bar at the bottom.

```
Pepsi · soft drinks · Offer #12                    [Back to Deal Room]
Competitors: Coca-Cola · cooldown 60 days

Tier 1 · 6 creators                                ┌ Totals ─────────────┐
┌ card ──────────┐ ┌ card ──────────┐              │ €38 450.00          │
│ avatar  Name   │ │ ...            │              │ of €40 000 budget   │
│ Global Records │ │                │              │ €1 550.00 left      │
│ 412K views     │ │                │              │ 5 of 6 included     │
│ [Clean] [Soft…]│ │                │              │ Edited · not saved  │
│ CPM €10.00 ─●─ │ │                │              │ [Reset all]         │
│ €4 120.00  [✓] │ │                │              └─────────────────────┘
└────────────────┘ └────────────────┘
Blocked and excluded · 2
┌ card (dimmed) ─ Hard Block: Coca-Cola post 12 days ago ─ €3 200.00 not in total ┐
```

**`components/OfferCreatorCard.tsx`.** Avatar, name, entity, median views, match score;
badges: one `SeverityBadge` per finding with an `exposure` (opens `EvidenceViewer` on that
exposure, AC1), a static pill for a finding without one, and a "Clean" pill when there are
no findings. The finding's `reason` as secondary text. Price in tabular numbers. Include
toggle: a switch with the label "Include in offer" (≥ 44 px target). An over-budget creator
starts off with a note "Over budget at the offer's run"; turning it on is allowed.
`PriceSlider` below the price. The excluded variant: dimmed, no toggle, no slider, the
blocking reason visible, the price marked "not in total" (AC1).

**`components/PriceSlider.tsx`.** Native `<input type="range">` (keyboard and screen-reader
support for free), labelled "CPM for {name}", with the value shown as "€10.00 CPM" and a
Reset link when it differs from the offer's CPM. Range 50%–200% of the offer CPM on a
€0.50 grid (min rounded up, max rounded down to the grid; the offer CPM is always reachable
through Reset even if it falls off the grid). `onChange` dispatches `setCpm`; nothing else
happens, so no request (AC2).

**Totals panel (`components/OfferTotals.tsx`).** Total, budget, remaining or "€X over budget"
(the over-budget state in the warning colour with an icon, not colour alone), included
count, and "Edited · not saved" with Reset all when `isEdited`. The total is
`aria-live="polite"`.

**Performance (AC5).** State updates are a few integer additions over ≤ 30 creators; no
memo tricks needed. Measured in the browser: drive the slider with the keyboard on the real
offer, timing `performance.now()` from the input event to the next committed paint of the
total (a `useEffect` mark behind a `?perf` query flag, removed or kept off by default), and
record the numbers in the PR.

**RunProgress (AC6, second half).** Already shown on the Deal Room during the run (#12). This
issue re-verifies it by hand on the real backend and ticks it; nothing moves.

**Testing.** Vitest + Testing Library: `pricing` (above), `offer-state` (toggle off/on restores
the backend total exactly; CPM change reprices one creator; reset; excluded never counted),
`OfferEditor` on the `offer.json` fixture (cards render with badges; a badge click opens the
evidence dialog; blocked section has no toggle; toggle and slider change the total with
`fetch` spied and never called), `PriceSlider` (range bounds, reset), `OfferView` error and
404 paths with a mocked `serverApi`. By hand on real data: run the demo-story brief, compare
the page total with `GET /api/offers/{id}`'s `tier1.total_eur` at defaults and after a
toggle off and on (AC3), check the hard-blocked demo creator's evidence opens (AC1).

## Left to the builder

Visual treatment after the HIG skill; copy wording; the narrow-screen breakpoint; whether
`OfferEditor` splits further; the skeleton shape.

## Calls I made (for Emanuel to check)

- Slider range 50%–200% of the offer CPM, €0.50 steps, with Reset.
- Over-budget creators can be switched on; the panel shows "€X over budget" instead of
  blocking.
- Edits are local and the page says "Edited · not saved"; a reload resets.
- RunProgress stays on the Deal Room; #13 re-verifies it rather than moving it.
- Findings without evidence render as a static pill; "Clean" when a creator has none.
- Builder check done by me reading the doc as the builder, not by a subagent (CLAUDE.md's
  no-agent-reviewer rule).
