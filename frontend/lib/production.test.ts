import { describe, expect, it } from "vitest";
import raw from "../../contracts/mocks/production_analysis.json";
import {
  budgetSentence,
  diffLines,
  diffWords,
  formatEurWhole,
  playedBy,
  slotsByScene,
  type ProductionAnalysis,
} from "./production";

const fixture = raw as ProductionAnalysis;

describe("budgetSentence", () => {
  it("writes the backend's budget_recovery for the fixture, as sent", () => {
    expect(budgetSentence(fixture.budget_recovery)).toBe(
      "Budget €250,000 → €60,000 covered by 3 approved slots (24%)",
    );
  });

  it("uses the singular for one slot", () => {
    expect(
      budgetSentence({ budget_eur: 250000, covered_eur: 15000, approved_slots: 1, percent: 6 }),
    ).toMatch(/covered by 1 approved slot \(6%\)$/);
  });

  it("names only what is covered when no budget is set", () => {
    expect(budgetSentence({ budget_eur: null, covered_eur: 24000, approved_slots: 1, percent: null })).toBe(
      "€24,000 covered by 1 approved slot",
    );
    expect(budgetSentence({ budget_eur: null, covered_eur: 0, approved_slots: 0, percent: null })).toBe(
      "€0 covered by 0 approved slots",
    );
  });

  it("does not re-round the backend percent", () => {
    expect(
      budgetSentence({ budget_eur: 3, covered_eur: 1, approved_slots: 1, percent: 33.3 }),
    ).toMatch(/\(33.3%\)$/);
  });
});

describe("playedBy", () => {
  const cast = [
    { creator_id: 7, name: "Theo Zeciu", character: " anda ", reach_uplift_percent: 3.6 },
    { creator_id: 8, name: "Selly", character: null, reach_uplift_percent: 0 },
  ];

  it("finds the cast member playing the slot's character, trimmed and case ignored", () => {
    expect(playedBy({ character: "ANDA" }, cast)?.name).toBe("Theo Zeciu");
  });

  it("finds no one for a slot without a character or a character nobody plays", () => {
    expect(playedBy({ character: null }, cast)).toBeUndefined();
    expect(playedBy({ character: "TUDOR" }, cast)).toBeUndefined();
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

describe("diffLines", () => {
  const texts = (line: { text: string }[]) => line.map((t) => t.text).join("");
  const changed = (line: { text: string; changed: boolean }[]) =>
    line.filter((t) => t.changed).map((t) => t.text);

  it("marks only the inserted line when a rewrite adds one", () => {
    const lines = diffLines(["A b c", "D e f"], ["New line", "A b c", "D e f"]);
    expect(lines.map(texts)).toEqual(["New line", "A b c", "D e f"]);
    expect(changed(lines[0]!)).toEqual(["New", "line"]);
    expect(changed(lines[1]!)).toEqual([]);
    expect(changed(lines[2]!)).toEqual([]);
  });

  it("keeps later lines aligned when a rewrite drops one", () => {
    const lines = diffLines(["A b c", "D e f", "G h i"], ["A b c", "G h i"]);
    expect(lines.map((l) => changed(l))).toEqual([[], []]);
  });

  it("returns one token list per rewritten line, empty lines included", () => {
    const lines = diffLines(["a"], ["a", "", "b"]);
    expect(lines.map(texts)).toEqual(["a", "", "b"]);
    expect(changed(lines[2]!)).toEqual(["b"]);
  });
});
