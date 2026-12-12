import { describe, expect, it } from "vitest";
import raw from "../../contracts/mocks/production_analysis.json";
import {
  budgetFigures,
  budgetSentence,
  diffWords,
  formatEurWhole,
  isCovered,
  slotsByScene,
  type ProductionAnalysis,
  type Slot,
} from "./production";

const fixture = raw as ProductionAnalysis;

describe("isCovered", () => {
  it("counts approved, published, reserved and sold sponsor slots", () => {
    expect(fixture.slots.filter(isCovered).map((s) => s.id)).toEqual([3, 7, 8]);
  });

  it("never counts internal slots, drafts or rejected slots", () => {
    const base = fixture.slots[0] as Slot;
    expect(isCovered({ ...base, is_internal: true, status: "approved" })).toBe(false);
    expect(isCovered({ ...base, status: "draft" })).toBe(false);
    expect(isCovered({ ...base, status: "rejected" })).toBe(false);
    expect(isCovered({ ...base, status: "reserved" })).toBe(true);
    expect(isCovered({ ...base, status: "sold" })).toBe(true);
  });
});

describe("budgetFigures and budgetSentence", () => {
  it("writes the bar sentence for the fixture", () => {
    expect(budgetSentence(budgetFigures(250000, [15000, 15000, 30000]))).toBe(
      "Budget €250,000 → €60,000 covered by 3 approved slots (24%)",
    );
  });

  it("uses the singular for one slot", () => {
    expect(budgetSentence(budgetFigures(250000, [15000]))).toMatch(
      /covered by 1 approved slot \(6%\)$/,
    );
  });

  it("shows 0% for a zero budget", () => {
    const f = budgetFigures(0, [5000]);
    expect(f.percent).toBe(0);
    expect(f.barPercent).toBe(0);
  });

  it("caps the bar at 100% but keeps the real percent", () => {
    const f = budgetFigures(250000, [300000]);
    expect(f.percent).toBe(120);
    expect(f.barPercent).toBe(100);
  });

  it("rounds the percent to a whole number", () => {
    expect(budgetFigures(3, [1]).percent).toBe(33);
  });
});

describe("formatEurWhole", () => {
  it("drops the cents only when there are none", () => {
    expect(formatEurWhole(123450)).toBe("€1,234.50");
    expect(formatEurWhole(25000000)).toBe("€250,000");
  });
});

describe("slotsByScene", () => {
  it("groups slots by scene number in their order", () => {
    const byScene = slotsByScene(fixture.slots);
    expect(byScene.get(1)!.map((s) => s.id)).toEqual([1, 2]);
    expect(byScene.get(5)).toBeUndefined();
  });
});

describe("diffWords", () => {
  it("marks the words a rewrite adds or changes", () => {
    const tokens = diffWords(
      "ANDA ia o doză din frigider.",
      "ANDA ia o doză rece din frigiderul portabil.",
    );
    expect(tokens.map((t) => t.text).join("")).toBe("ANDA ia o doză rece din frigiderul portabil.");
    expect(tokens.filter((t) => t.changed).map((t) => t.text)).toEqual([
      "rece",
      "frigiderul",
      "portabil.",
    ]);
  });

  it("marks nothing for an identical line and everything against an empty one", () => {
    expect(diffWords("a b", "a b").some((t) => t.changed)).toBe(false);
    expect(diffWords("", "x y").filter((t) => t.changed).map((t) => t.text)).toEqual(["x", "y"]);
  });
});
