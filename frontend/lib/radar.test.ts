import { describe, expect, it } from "vitest";
import rawCampaigns from "../../contracts/mocks/campaigns.json";
import rawOpportunities from "../../contracts/mocks/opportunities.json";
import {
  BUDGET_TIER_LABEL,
  formatDateRange,
  formatScore,
  groupOpportunities,
  type Campaign,
  type Opportunity,
} from "./radar";

const campaigns = rawCampaigns as Campaign[];
const opportunities = rawOpportunities as Opportunity[];

describe("groupOpportunities", () => {
  it("nests each campaign's opportunities under it, best score first", () => {
    const { groups, orphans } = groupOpportunities(campaigns, opportunities);
    expect(groups.map((g) => g.campaign.brand)).toEqual(["Wolt", "Vodafone"]);
    expect(groups[0]!.opportunities.map((o) => o.brand)).toEqual(["Glovo", "Bolt Food"]);
    expect(groups[1]!.opportunities.map((o) => o.brand)).toEqual(["Orange", "Digi"]);
    expect(orphans).toEqual([]);
  });

  it("sorts by score whatever order the backend sends", () => {
    const { groups } = groupOpportunities(campaigns, [...opportunities].reverse());
    expect(groups[0]!.opportunities.map((o) => o.brand)).toEqual(["Glovo", "Bolt Food"]);
  });

  it("keeps an opportunity whose campaign is not in the list", () => {
    const orphan = { ...opportunities[0]!, id: 50, campaign_id: 99, brand: "Tazz" };
    const { orphans } = groupOpportunities(campaigns, [...opportunities, orphan]);
    expect(orphans.map((o) => o.brand)).toEqual(["Tazz"]);
  });
});

describe("formatting", () => {
  it("shows the score as a whole percent", () => {
    expect(formatScore(0.91)).toBe("91%");
    expect(formatScore(0.555)).toBe("56%");
  });

  it("writes the date range with the year once, or both years when they differ", () => {
    expect(formatDateRange("2026-11-10", "2026-12-05")).toBe("10 Nov – 5 Dec 2026");
    expect(formatDateRange("2025-12-20", "2026-01-04")).toBe("20 Dec 2025 – 4 Jan 2026");
  });

  it("labels the budget tier", () => {
    expect(BUDGET_TIER_LABEL.high).toBe("High budget");
    expect(BUDGET_TIER_LABEL.mid).toBe("Mid budget");
  });
});
