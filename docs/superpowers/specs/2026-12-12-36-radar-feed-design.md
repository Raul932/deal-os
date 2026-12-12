# #36 Market Radar feed: design

Issue #36 (P4, frontend). Short design: a small change on top of the #21 draft screen.

## Intent

The Radar workspace is where the group spots a rival's campaign on outside creators and
turns it into a pitch for a competitor in one click. The #21 draft already reads the real
feed (`GET /api/radar/campaigns`, `GET /api/radar/opportunities`, real since #33). #36
finishes it: show how the spend estimate is computed, warn before pitching against an
ecosystem partner, let the user re-scan, and add Build counter-campaign.

## Goals

- Spend estimate keeps its "estimate" label and shows its formula on hover.
- Opportunity cards show competitor, why now, score and Build counter-campaign, sorted by
  score (already true per campaign group and for orphans); a card whose
  `campaign_brand_is_partner` is true shows a warning.
- Scan now calls `POST /api/radar/scan`, shows the counts and refreshes the feed.
- Build counter-campaign streams `POST /api/radar/opportunities/{id}/build` through
  `RunProgress`, then opens `/offers/{id}`; the offer page shows a "Radar" tag when
  `offer.source === "radar"`.

## Non-goals

- Pitch modal and cooldown list (#37).
- Any backend change. The build endpoint is Dev 1's #34.

## Anti-goals

- Presenting mock data as live. Today the build endpoint is a stub that always returns
  offer 1. A Build button that opens offer 1 would show a fake counter-campaign as real.

## Constraints

- Frontend lane only (`frontend/`). No contract change, so no `pnpm types`.
- Every euro figure comes from the backend or `lib/pricing.ts`; the hover shows the formula
  text, not a recomputed number (the feed has no per-creator median views).
- Formula, matching `services/pricing.py` and `graphs/radar.py`: each creator's price =
  median views of the last 10 posts ÷ 1000 × CPM, counted once per creator, summed.
- `OfferView` is also touched by #20 (Tier toggle, other worktree): keep the tag change to
  the header so the merge conflict stays small.

## Approaches

1. **Build all now, Build gated off until #34 is real (picked).** Ship the whole UI and its
   tests against the contract; the Build button renders only when a frontend flag
   (`RADAR_BUILD_LIVE` in `lib/radar.ts`) is true, and it ships false. The PR says
   "Part of #36": every criterion except Build ticks on real data. When #34 merges, a small
   follow-up flips the flag, checks Build on real data and closes #36.
2. Split Build into its own issue blocked by #34. Cleaner tracking, but an extra issue and
   the Build UI waits.
3. Build against the stub and close #36. Rejected: ticks an acceptance criterion that was
   never checked on real data, and shows offer 1 as a counter-campaign.

Emanuel picked 1.

## Design

- **Spend hover:** the "~€X spend (estimate)" line on `CampaignCard` becomes a tooltip
  trigger (`components/ui/tooltip.tsx`, focusable for keyboard) with the formula text.
- **Partner warning:** `OpportunityCard` shows a warning row (icon + text, not colour
  alone) when `campaign_brand_is_partner`: "{campaign_brand} is an ecosystem partner:
  pitching a competitor against them puts the partnership at risk."
- **Scan now:** client component `ScanButton` in the page header. Uses the browser `api`
  client (`X-Org-Id` from the org cookie), disables while running, shows
  "Scanned N exposures: N campaigns, N opportunities" and calls `router.refresh()`. 503
  (no LLM key or demo-mode cache miss) and other errors show an inline message.
- **Build:** client component `BuildButton` inside `OpportunityCard` (gated by
  `RADAR_BUILD_LIVE`). Same run pattern as `BriefIntake`: ref lock against double clicks,
  `streamRun` with `upsertStep`, `RunProgress` under the card, `router.push` to the offer,
  failed running step turns to error with the message, abort on unmount.
- **Radar tag:** `OfferView` header shows a "Radar" badge when `source === "radar"`.
- **Tests (Vitest):** formula tooltip text; warning present only for partner campaigns;
  Scan now calls the endpoint, shows counts, refreshes, shows error on 503; Build hidden
  while the flag is false, and with the flag on it streams steps and pushes `/offers/{id}`;
  Radar tag present only for radar offers. Then `pnpm check:fe` and `/impeccable audit`.

## Left to the builder

Exact copy and layout of the counts message and the warning row; whether Scan now's
result message clears on the next scan or after a delay.
