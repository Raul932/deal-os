import { describe, expect, it } from "vitest";

import offer from "../../contracts/mocks/offer.json";
import {
  cpmRange,
  creatorPriceCents,
  feeRange,
  formatEur,
  offerPriceCents,
  offerTotalCents,
  toCents,
} from "./pricing";

describe("pricing, ported from backend/app/services/pricing.py", () => {
  it("prices the three hand-calculated tiers like test_pricing.py", () => {
    expect(creatorPriceCents(30_000, 8)).toBe(24_000);
    expect(creatorPriceCents(85_000, 10)).toBe(85_000);
    expect(creatorPriceCents(600_000, 14)).toBe(840_000);
  });

  it("uses the creator's own CPM and rounds half-up", () => {
    expect(creatorPriceCents(1_234_567, 12.5)).toBe(1_543_209); // 15432.0875
  });

  it("rounds the decimal as written, like Python cents()", () => {
    expect([0.125, 2.675, 1.005, 0.285, 10.075].map(toCents)).toEqual([13, 268, 101, 29, 1008]);
    expect(toCents(0)).toBe(0);
    expect(toCents(1e-7)).toBe(0);
    expect(toCents(-2.675)).toBe(-268); // half away from zero, as Decimal ROUND_HALF_UP
  });

  it("expands exponent notation before rounding", () => {
    expect(String(4.9e-7)).toBe("4.9e-7");
    expect(toCents(4.9e-7)).toBe(0);
  });

  it("sums totals exactly, like offer_total", () => {
    expect(offerTotalCents([850, 15_432.09, 36_000])).toBe(5_228_209);
    expect(offerTotalCents([0.1, 0.2])).toBe(30);
    expect(offerTotalCents([])).toBe(0);
  });

  it("matches the fixture's backend total and every fixture price", () => {
    const included = offer.tier1.creators.filter((c) => c.included).map((c) => c.price_eur);
    expect(offerTotalCents(included)).toBe(toCents(offer.tier1.total_eur));
    for (const c of offer.tier1.creators) {
      expect(creatorPriceCents(c.median_views_10, c.cpm_eur)).toBe(toCents(c.price_eur));
    }
  });

  it("formats euros with two decimals", () => {
    expect(formatEur(1_543_209)).toBe("€15,432.09");
    expect(formatEur(0)).toBe("€0.00");
  });
});

describe("offerPriceCents, the same cases as test_offer_price_matches_the_frontend", () => {
  it.each([
    [25_000, 5, 0.9, 11_250_000],
    [4000, 1, 1, 400_000],
    [1250, 1.8, 0.9, 202_500],
    [33.35, 1.5, 1, 5003], // 50.025 exactly: half-up once
  ])("offer_price(%s, %s, %s) is %s cents", (base, category, partner, cents) => {
    expect(offerPriceCents(base, category, partner)).toBe(cents);
  });

  it("prices a fee edit with the run's multipliers", () => {
    expect(offerPriceCents(5000, 1.8, 0.9)).toBe(810_000);
  });
});

describe("feeRange", () => {
  it("spans 50%–200% of the fee on a €100 grid, never below €100", () => {
    expect(feeRange(4000)).toEqual({ min: 2000, max: 8000, step: 100 });
    expect(feeRange(150)).toEqual({ min: 100, max: 300, step: 100 });
  });
});

describe("cpmRange", () => {
  it("spans 50%–200% of the offer CPM on a €0.50 grid", () => {
    expect(cpmRange(10)).toEqual({ min: 5, max: 20, step: 0.5 });
    expect(cpmRange(12.25)).toEqual({ min: 6.5, max: 24.5, step: 0.5 });
    expect(cpmRange(0.6).min).toBe(0.5);
  });
});
