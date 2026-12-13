# #179 Comments per view: readable small ratios: plan

Spec: `docs/superpowers/specs/2026-12-13-179-engagement-format-design.md`

1. Add failing cases to `frontend/lib/creators.test.ts` (0.0005, 0.0027, 0.00013, 0.0099).
   Run `pnpm --dir frontend test lib/creators.test.ts`: the new test fails ("0.1%" for
   0.0005). AC 1.
2. In `formatEngagement`, use `toPrecision(2)` for 0 < percent < 1, otherwise `toFixed(1)`.
   The existing cases (2.1%, 0.0%, "—") still pass. AC 1, AC 2.
3. Run eslint on both files and `pnpm --dir frontend typecheck`.
4. Open `/creators/18` (Selly) on real data: it shows "0.046%". AC 3.
