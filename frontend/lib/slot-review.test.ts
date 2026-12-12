import { describe, expect, it } from "vitest";
import fixture from "../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis, Slot } from "./production";
import { approvedCount, canReview, parsePriceInput, PRICE_ERROR, slotNoun } from "./slot-review";

describe("parsePriceInput", () => {
  it("parses whole and decimal prices with a dot or a comma", () => {
    expect(parsePriceInput("1500")).toEqual({ ok: true, valueEur: 1500 });
    expect(parsePriceInput(" 1500.5 ")).toEqual({ ok: true, valueEur: 1500.5 });
    expect(parsePriceInput("99,99")).toEqual({ ok: true, valueEur: 99.99 });
  });

  it("rejects zero, negative, three-decimal, non-numeric and blank prices", () => {
    for (const t of ["0", "0.00", "-3", "12.345", "abc", "", "  ", "1e3", "1.000.000"]) {
      expect(parsePriceInput(t)).toEqual({ ok: false, error: PRICE_ERROR });
    }
  });
});

describe("canReview", () => {
  it("allows review only of draft, approved and rejected slots", () => {
    const yes: Slot["status"][] = ["draft", "approved", "rejected"];
    const no: Slot["status"][] = ["published", "reserved", "sold"];
    expect(yes.every(canReview)).toBe(true);
    expect(no.some(canReview)).toBe(false);
  });
});

describe("approvedCount", () => {
  it("counts approved slots in the fixture", () => {
    expect(approvedCount((fixture as ProductionAnalysis).slots)).toBe(2);
  });
});

describe("slotNoun", () => {
  it("picks the noun by count", () => {
    expect([slotNoun(1), slotNoun(0), slotNoun(2)]).toEqual(["slot", "slots", "slots"]);
  });
});
