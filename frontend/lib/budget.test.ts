import { describe, expect, it } from "vitest";

import { parseBudget } from "./budget";

function value(text: string): number | string {
  const parsed = parseBudget(text);
  return parsed.ok ? parsed.value : parsed.error;
}

describe("parseBudget", () => {
  it("reads Romanian and European separators", () => {
    expect(value("250.000")).toBe(250000);
    expect(value("250.000,50")).toBe(250000.5);
    expect(value("1.250.000")).toBe(1250000);
    expect(value("1,5")).toBe(1.5);
    expect(value("1500,5")).toBe(1500.5);
  });

  it("reads English separators and plain numbers", () => {
    expect(value("250,000")).toBe(250000);
    expect(value("250,000.50")).toBe(250000.5);
    expect(value("1,250,000")).toBe(1250000);
    expect(value("250000")).toBe(250000);
    expect(value("1500.5")).toBe(1500.5);
    expect(value("0,5")).toBe(0.5);
  });

  it("ignores spaces and the euro sign", () => {
    expect(value("€ 250 000")).toBe(250000);
    expect(value(" 1 500.5 ")).toBe(1500.5);
    expect(value("250.000 EUR")).toBe(250000);
  });

  it("refuses what it would have to guess", () => {
    for (const text of ["1.2345", "1,2.3", "12.34.56", "1.234,567", "1,234.5,6", "250.00.000", "1..5", "12a"]) {
      const parsed = parseBudget(text);
      expect(parsed.ok, text).toBe(false);
    }
    expect(value("1.2345")).toMatch(/Unclear number/);
  });

  it("refuses an empty, zero or negative amount", () => {
    for (const text of ["", "0", "0,00", "-5", "€"]) {
      expect(value(text), text).toBe("Enter a budget above €0");
    }
  });
});
