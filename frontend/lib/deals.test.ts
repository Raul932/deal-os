import { describe, expect, it } from "vitest";

import offersFixture from "../../contracts/mocks/offers.json";
import { budgetShare, filterDeals, formatBuilt, statusCounts, type OfferSummary } from "./deals";

const DEALS = offersFixture as OfferSummary[];

describe("statusCounts", () => {
  it("counts the fixture's deals per status", () => {
    expect(statusCounts(DEALS)).toEqual({ all: 3, draft: 1, sent: 1, won: 1, lost: 0 });
  });

  it("is all zeros with no deals", () => {
    expect(statusCounts([])).toEqual({ all: 0, draft: 0, sent: 0, won: 0, lost: 0 });
  });
});

describe("filterDeals", () => {
  it("keeps only the chip's status", () => {
    expect(filterDeals(DEALS, "sent", "").map((d) => d.brand)).toEqual(["eMAG"]);
  });

  it("keeps every deal under All with no query", () => {
    expect(filterDeals(DEALS, "all", "")).toHaveLength(3);
  });

  it("matches the brand ignoring case and diacritics", () => {
    expect(filterDeals(DEALS, "all", "pep").map((d) => d.brand)).toEqual(["Pepsi"]);
    const local = { ...DEALS[0], brand: "Țuică Șpritz" };
    expect(filterDeals([local], "all", "TUICA")).toHaveLength(1);
  });

  it("is empty when the query matches nothing", () => {
    expect(filterDeals(DEALS, "all", "zzz")).toEqual([]);
  });
});

describe("budgetShare", () => {
  it("is the share of the budget", () => {
    expect(budgetShare(39600, 40000)).toBe(0.99);
  });

  it("caps at 1 past the budget", () => {
    expect(budgetShare(50000, 40000)).toBe(1);
  });

  it("is null without a positive budget", () => {
    expect(budgetShare(100, null)).toBeNull();
    expect(budgetShare(100, undefined)).toBeNull();
    expect(budgetShare(100, 0)).toBeNull();
  });
});

describe("formatBuilt", () => {
  it("reads Today with the local time on the same day", () => {
    expect(formatBuilt("2026-12-12T16:44:04Z", new Date("2026-12-12T19:00:00Z"), "Europe/Bucharest")).toBe(
      "Today 18:44",
    );
  });

  it("reads the day and month on another day", () => {
    expect(formatBuilt("2026-12-12T16:44:04Z", new Date("2026-12-13T19:00:00Z"), "Europe/Bucharest")).toBe(
      "12 Dec",
    );
  });

  it("uses the local day, not the UTC day", () => {
    // 23:30 UTC on the 11th is 01:30 on the 12th in Bucharest.
    expect(formatBuilt("2026-12-11T23:30:00Z", new Date("2026-12-12T08:00:00Z"), "Europe/Bucharest")).toBe(
      "Today 01:30",
    );
  });
});
