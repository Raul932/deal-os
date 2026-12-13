import { describe, expect, it } from "vitest";

import offer from "../../contracts/mocks/offer.json";
import {
  applyTermsCents,
  cpmRange,
  creatorPriceCents,
  effectiveCpmCents,
  packagePosts,
  packageViews,
  isHighCpm,
  offerPriceCents,
  formatEur,
  offerTotalCents,
  packageTotalCents,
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

describe("cpmRange", () => {
  it("spans 50%–200% of the offer CPM on a €0.50 grid", () => {
    expect(cpmRange(10)).toEqual({ min: 5, max: 20, step: 0.5 });
    expect(cpmRange(12.25)).toEqual({ min: 6.5, max: 24.5, step: 0.5 });
    expect(cpmRange(0.6).min).toBe(0.5);
  });
});

describe("cpmRange cap", () => {
  it("never goes above the backend's 1000", () => {
    expect(cpmRange(600).max).toBe(1000);
    expect(cpmRange(2000).max).toBeLessThanOrEqual(2000);
  });
});

describe("offerPriceCents", () => {
  it("is base × category × partner, rounded half-up once", () => {
    expect(offerPriceCents(10000, 1.5, 1)).toBe(1500000);
    expect(offerPriceCents(5000, 1.5, 1)).toBe(750000);
    expect(offerPriceCents(100, 1.005, 1)).toBe(10050);
    expect(offerPriceCents(0.01, 1.5, 1)).toBe(2); // 0.015 → 0.02
    expect(offerPriceCents(1234.56, 1.25, 0.9)).toBe(138888); // 1388.88 exactly
    expect(offerPriceCents(10, 1, 1)).toBe(1000);
  });
});

describe("offerPriceCents, the same cases as test_offer_price_matches_the_frontend", () => {
  it.each([
    [25000, 5.0, 0.9, 11_250_000],
    [4000, 1.0, 1.0, 400_000],
    [1250, 1.8, 0.9, 202_500],
    [33.35, 1.5, 1.0, 5003], // 50.025 exactly: half-up once
    [5000, 1.8, 0.9, 810_000], // a fee edit: fee × the run's multipliers
  ])("%d × %d × %d is %d cents", (base, category, partner, cents) => {
    expect(offerPriceCents(base, category, partner)).toBe(cents);
  });
});

describe("packageTotalCents, the same cases as the deliverable tests in test_pricing.py", () => {
  it("the default package costs the creator price", () => {
    expect(packageTotalCents(3500, [{ share: 1, quantity: 1 }])).toBe(350000);
  });

  it("one more deliverable at a quarter", () => {
    expect(
      packageTotalCents(3500, [
        { share: 1, quantity: 1 },
        { share: 0.25, quantity: 1 },
      ]),
    ).toBe(437500);
  });

  it("rounds each unit before it multiplies", () => {
    expect(packageTotalCents(333.33, [{ share: 0.25, quantity: 1 }])).toBe(8333);
    expect(
      packageTotalCents(333.33, [
        { share: 1, quantity: 1 },
        { share: 0.25, quantity: 3 },
      ]),
    ).toBe(58332);
  });
});

describe("applyTermsCents, the same cases as the deal-term tests in test_pricing.py", () => {
  it("gives the issue's figures", () => {
    expect(applyTermsCents(3500, [1.3])).toBe(455000);
    expect(applyTermsCents(3500, [1.3, 1.3])).toBe(591500);
    expect(applyTermsCents(3500, [1.3, 1.3, 1.2])).toBe(709800);
    expect(applyTermsCents(3500, [])).toBe(350000);
  });

  it("rounds once", () => {
    expect(applyTermsCents(583.32, [1.3, 1.2])).toBe(90998); // 909.9792
  });

  it("is offerPriceCents with two factors", () => {
    expect(applyTermsCents(33.35, [1.5, 1])).toBe(offerPriceCents(33.35, 1.5, 1));
  });
});

describe("effectiveCpmCents and isHighCpm, the same cases as the reach tests in test_pricing.py", () => {
  it("gives the offer CPM over the projected views", () => {
    // 100,000 + 40,000 projected views at €3,900.00
    expect(effectiveCpmCents(390000, 140_000)).toBe(2786); // 27.857…
    expect(effectiveCpmCents(0, 0)).toBeNull();
  });

  it("gives €25.00 for €3,500.00 over 140,000 views", () => {
    expect(effectiveCpmCents(350000, 140_000)).toBe(2500);
  });

  it("flags a creator at three times the offer CPM or more", () => {
    expect(isHighCpm(44843, 10000, 3)).toBe(true);
    expect(isHighCpm(30000, 10000, 3)).toBe(true); // exactly 3x counts
    expect(isHighCpm(8358, 2786, 3)).toBe(true); // 3 × 27.86, exact
    expect(isHighCpm(5688, 2425, 3)).toBe(false);
    expect(isHighCpm(5000, null, 3)).toBe(false);
  });
});

describe("packagePosts and packageViews, the same cases as test_package_posts_and_views", () => {
  it("counts each deliverable as one post, and the standard package as one", () => {
    expect(packagePosts([1])).toBe(1);
    expect(packagePosts([2, 1])).toBe(3);
    expect(packagePosts([])).toBe(1);
    expect(packagePosts([0, 2])).toBe(2);
  });

  it("projects the median views per post times the posts, 0 without views", () => {
    expect(packageViews(2_427, 3)).toBe(7_281);
    expect(packageViews(0, 3)).toBe(0);
    expect(effectiveCpmCents(3 * 3500, packageViews(2_427, 3))).toBe(effectiveCpmCents(3500, 2_427));
    expect(effectiveCpmCents(10500, packageViews(0, 3))).toBeNull();
  });
});
