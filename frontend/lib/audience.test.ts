import { describe, expect, it } from "vitest";

import profile from "../../contracts/mocks/creator_profile.json";
import {
  audienceChips,
  bandLabel,
  confidenceLevel,
  formatShare,
  sentimentLabel,
  sortedShares,
  sourceLabel,
  type Audience,
} from "./audience";

const estimate = profile.estimated_audience as Audience;
const verified = profile.verified_audience as Audience;

describe("formatShare and bandLabel", () => {
  it("rounds to a whole percent", () => {
    expect(formatShare(0.484)).toBe("48%");
    expect(formatShare(0.125)).toBe("13%");
    expect(formatShare(0)).toBe("0%");
  });

  it("writes an age band with an en dash", () => {
    expect(bandLabel("18-24")).toBe("18–24");
    expect(bandLabel("35+")).toBe("35+");
  });
});

describe("sortedShares", () => {
  it("sorts by share, then by key", () => {
    expect(sortedShares({ a: 0.2, b: 0.5, c: 0.2 })).toEqual([
      ["b", 0.5],
      ["a", 0.2],
      ["c", 0.2],
    ]);
  });

  it("gives nothing for empty or missing shares", () => {
    expect(sortedShares({})).toEqual([]);
    expect(sortedShares(null)).toEqual([]);
    expect(sortedShares(undefined)).toEqual([]);
  });
});

describe("audienceChips", () => {
  it("names the top age band and the top country", () => {
    expect(audienceChips(estimate)).toEqual(["18–24 · 48%", "RO 82%"]);
  });

  it("leaves out a dimension with no shares", () => {
    expect(audienceChips({ ...estimate, age_band_shares: {}, country_shares: { RO: 1 } })).toEqual([
      "RO 100%",
    ]);
    expect(audienceChips({ ...estimate, age_band_shares: {}, country_shares: {} })).toEqual([]);
  });
});

describe("confidenceLevel", () => {
  it("is High from 0.7, Medium from 0.4, else Low", () => {
    expect(confidenceLevel(0.7)).toBe("High");
    expect(confidenceLevel(0.69)).toBe("Medium");
    expect(confidenceLevel(0.4)).toBe("Medium");
    expect(confidenceLevel(0.39)).toBe("Low");
  });

  it("is null without a confidence", () => {
    expect(confidenceLevel(null)).toBeNull();
    expect(confidenceLevel(undefined)).toBeNull();
  });
});

describe("sourceLabel", () => {
  it("names a verified audience by how it was verified", () => {
    expect(sourceLabel(verified)).toBe("Verified audience");
    expect(sourceLabel({ ...verified, verified_via: "import" })).toBe("Verified (imported)");
  });

  it("gives an estimate its confidence level", () => {
    expect(sourceLabel(estimate)).toBe("Estimated · High confidence");
    expect(sourceLabel({ ...estimate, confidence: 0.5 })).toBe("Estimated · Medium confidence");
    expect(sourceLabel({ ...estimate, confidence: null })).toBe("Estimated");
  });
});

describe("sentimentLabel", () => {
  it("is Positive above 0.2, Negative below -0.2, else Mixed", () => {
    expect(sentimentLabel(0.64)).toBe("Positive");
    expect(sentimentLabel(0.2)).toBe("Mixed");
    expect(sentimentLabel(-0.2)).toBe("Mixed");
    expect(sentimentLabel(-0.21)).toBe("Negative");
  });

  it("is null without a sentiment", () => {
    expect(sentimentLabel(null)).toBeNull();
    expect(sentimentLabel(undefined)).toBeNull();
  });
});
