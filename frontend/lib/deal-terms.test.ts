import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/offer.json";
import { NO_TERMS, sameTerms, savedTerms, termFactors, termLines, type TermOptions } from "./deal-terms";
import type { Offer } from "./offer-state";

const OPTIONS = (fixture as Offer).term_options as TermOptions;

describe("termLines, the same labels and order as pricing.term_lines", () => {
  it("lists only the set terms", () => {
    expect(termLines({ exclusivity: "3_months", usage_rights: false, peak_season: true }, OPTIONS)).toEqual([
      { label: "Exclusivity, 3 months", factor: 1.3 },
      { label: "Peak season", factor: 1.2 },
    ]);
    expect(termLines(NO_TERMS, OPTIONS)).toEqual([]);
  });

  it("orders exclusivity, usage rights, peak season", () => {
    expect(termLines({ exclusivity: "6_months", usage_rights: true, peak_season: true }, OPTIONS)).toEqual([
      { label: "Exclusivity, 6 months", factor: 1.5 },
      { label: "Usage rights", factor: 1.3 },
      { label: "Peak season", factor: 1.2 },
    ]);
  });

  it("gives nothing without options", () => {
    expect(termLines({ exclusivity: "3_months", usage_rights: true, peak_season: true }, null)).toEqual([]);
  });
});

describe("termFactors and sameTerms", () => {
  it("are the factors of the set terms", () => {
    expect(termFactors({ exclusivity: "3_months", usage_rights: true, peak_season: false }, OPTIONS)).toEqual([
      1.3, 1.3,
    ]);
    expect(termFactors(NO_TERMS, OPTIONS)).toEqual([]);
  });

  it("compares every term", () => {
    expect(sameTerms(NO_TERMS, { exclusivity: "none", usage_rights: false, peak_season: false })).toBe(true);
    expect(sameTerms(NO_TERMS, { ...NO_TERMS, peak_season: true })).toBe(false);
    expect(sameTerms(NO_TERMS, { ...NO_TERMS, exclusivity: "6_months" })).toBe(false);
  });

  it("reads an offer with no terms as none set", () => {
    expect(savedTerms({})).toEqual(NO_TERMS);
    expect(savedTerms({ terms: { ...NO_TERMS, usage_rights: true } }).usage_rights).toBe(true);
  });
});
