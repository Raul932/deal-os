import { describe, expect, it } from "vitest";
import {
  CPM_ERROR,
  FACTOR_ERROR,
  FEE_ERROR,
  categoryLabel,
  changeCount,
  draftError,
  draftFromCreator,
  pricingSummary,
  toPreviewBody,
  toUpdateBody,
  type PricingDraft,
} from "./creator-pricing";
import type { CreatorSummary } from "./creators";

const INNA: CreatorSummary = {
  id: 3,
  name: "INNA",
  is_roster: true,
  handles: {},
  index_status: "ready",
  paid_exposures_count: 0,
  active_cooldowns_count: 0,
  is_premium: true,
  base_fee_eur: 25000,
  default_cpm_eur: null,
  refused_categories: ["spirits"],
  category_factors: { betting: 5 },
  platforms: [],
};

const draft = (over: Partial<PricingDraft> = {}): PricingDraft => ({
  ...draftFromCreator(INNA),
  ...over,
});

describe("draftFromCreator", () => {
  it("reads a base-fee creator's rules", () => {
    expect(draftFromCreator(INNA)).toEqual({
      mode: "premium",
      fee: "25000",
      cpm: "",
      rules: { betting: { kind: "own", own: "5" }, spirits: { kind: "never" } },
      extra: [],
    });
  });

  it("edits every creator by base fee, also one without a fee yet", () => {
    const d = draftFromCreator({ ...INNA, is_premium: false, base_fee_eur: null, default_cpm_eur: 12.5 });
    expect(d.mode).toBe("premium");
    expect(d.fee).toBe("");
  });
});

describe("changeCount", () => {
  it("is 0 for equal drafts", () => {
    expect(changeCount(draft(), draft())).toBe(0);
  });

  it("counts a changed own rule once", () => {
    expect(changeCount(draft(), draft({ rules: { ...draft().rules, betting: { kind: "own", own: "4" } } }))).toBe(1);
  });

  it("counts mode and fee", () => {
    expect(changeCount(draft(), draft({ mode: "cpm", fee: "20000" }))).toBe(2);
  });

  it("does not count added rows", () => {
    expect(changeCount(draft(), draft({ extra: ["cars"] }))).toBe(0);
  });

  it("counts a rule set back to default", () => {
    expect(changeCount(draft(), draft({ rules: { spirits: { kind: "never" } } }))).toBe(1);
  });
});

describe("draftError", () => {
  it.each(["", "0", "5,", "-3"])("refuses the fee %j", (fee) => {
    expect(draftError(draft({ fee }))).toBe(FEE_ERROR);
  });

  it("ignores the fee in views × CPM mode", () => {
    expect(draftError(draft({ mode: "cpm", fee: "" }))).toBeNull();
  });

  it.each(["0", "abc", "5,"])("refuses the CPM %j", (cpm) => {
    expect(draftError(draft({ mode: "cpm", cpm }))).toBe(CPM_ERROR);
  });

  it.each(["11", "0", "0.001", "", "5,"])("refuses the multiplier %j", (own) => {
    expect(draftError(draft({ rules: { betting: { kind: "own", own } } }))).toBe(FACTOR_ERROR);
  });

  it("accepts a valid draft", () => {
    expect(draftError(draft())).toBeNull();
    expect(draftError(draft({ rules: { betting: { kind: "own", own: "10" } } }))).toBeNull();
  });
});

describe("request bodies", () => {
  it("builds the PATCH body", () => {
    expect(toUpdateBody(draft())).toEqual({
      is_premium: true,
      base_fee_eur: 25000,
      default_cpm_eur: null,
      refused_categories: ["spirits"],
      category_factors: { betting: 5 },
    });
  });

  it("keeps the stored fee when views × CPM has an empty fee", () => {
    const body = toUpdateBody(draft({ mode: "cpm", fee: "", cpm: " 12.5 " }));
    expect(body).not.toHaveProperty("base_fee_eur");
    expect(body.default_cpm_eur).toBe(12.5);
    expect(body.is_premium).toBe(false);
  });

  it("builds the preview body with the added rows", () => {
    expect(toPreviewBody(draft({ extra: ["cars"] }))).toEqual({
      is_premium: true,
      base_fee_eur: 25000,
      default_cpm_eur: null,
      refused_categories: ["spirits"],
      category_factors: { betting: 5 },
      extra_categories: ["cars"],
    });
  });
});

describe("labels", () => {
  it("writes a category for people", () => {
    expect(categoryLabel("quick_service_restaurants")).toBe("Quick service restaurants");
    expect(categoryLabel("beer")).toBe("Beer");
  });

  it("sums up a creator's pricing", () => {
    expect(pricingSummary({ ...INNA, refused_categories: [] })).toBe("Base fee €25,000 · Betting × 5");
    expect(pricingSummary(INNA)).toBe("Base fee €25,000 · Betting × 5 · never spirits");
    expect(
      pricingSummary({ ...INNA, base_fee_eur: null, category_factors: {}, refused_categories: [] }),
    ).toBe("No base fee yet");
  });
});
