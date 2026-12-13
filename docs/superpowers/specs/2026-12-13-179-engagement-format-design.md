# #179 Comments per view: readable small ratios

## Problem

`formatEngagement` in `frontend/lib/creators.ts` writes every ratio with 1 decimal. Real
comments-per-view ratios are about 0.0001–0.004 (0.01–0.4%), so most creators show "0.0%"
or "0.1%" on the creator cards and the profile page.

## Decision

- From 0% to below 1%: 2 significant digits, trailing zeros removed (0.0005 → "0.05%",
  0.00046 → "0.046%").
- From 1% up: 1 decimal, as before (0.021 → "2.1%").
- Zero stays "0.0%". A missing value stays "—".

Rejected: "1 comment per N views". It reads well, but it changes the metric's caption and
the layout of both components for a display fix.

## Scope

Only `formatEngagement` and its test. Both callers (`CreatorCard`, `CreatorProfileView`)
change through it. No backend or contract change.
