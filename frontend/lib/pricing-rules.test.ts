import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/pricing_rules.json";
import { rulesDraft, rulesError, toRulesBody, validFactor, type PricingRulesView, type RulesDraft } from "./pricing-rules";

const view = fixture as PricingRulesView;

describe("rulesDraft / toRulesBody", () => {
  it("lists the categories with a default in the shared order", () => {
    expect(rulesDraft(view)).toEqual({
      rows: [
        { category: "energy_drinks", value: "1.15" },
        { category: "beer", value: "1.4" },
        { category: "betting", value: "1.8" },
      ],
      other: "1",
      partner: "0.9",
    });
  });

  it("round-trips the saved rules", () => {
    expect(toRulesBody(rulesDraft(view))).toEqual({
      other_factor: 1,
      partner_factor: 0.9,
      category_factors: { energy_drinks: 1.15, beer: 1.4, betting: 1.8 },
    });
  });

  it("sends what was typed, trimmed", () => {
    const d: RulesDraft = { rows: [{ category: "betting", value: " 2.5 " }], other: "1.2", partner: "0.8" };
    expect(toRulesBody(d)).toEqual({ other_factor: 1.2, partner_factor: 0.8, category_factors: { betting: 2.5 } });
  });
});

describe("rulesError", () => {
  const good = rulesDraft(view);

  it("accepts the saved rules", () => {
    expect(rulesError(good)).toBeNull();
  });

  it.each(["0", "", "11", "5,", "abc", "0.001", "-1"])("refuses a category multiplier of %j", (value) => {
    const d = { ...good, rows: [{ category: "betting", value }] };
    expect(rulesError(d)).toBe("Multipliers go from 0.01 to 10.");
  });

  it("checks all other categories and the partner discount too", () => {
    expect(rulesError({ ...good, other: "0" })).toBe("Multipliers go from 0.01 to 10.");
    expect(rulesError({ ...good, partner: "" })).toBe("Multipliers go from 0.01 to 10.");
  });

  it("takes the edges", () => {
    expect([validFactor("0.01"), validFactor("10")]).toEqual([true, true]);
  });
});
