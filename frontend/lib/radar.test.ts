import { describe, expect, it } from "vitest";
import rawCampaigns from "../../contracts/mocks/campaigns.json";
import rawOpportunities from "../../contracts/mocks/opportunities.json";
import {
  BUDGET_TIER_LABEL,
  BUILD_LABEL,
  CONTACT_STATUS_LABEL,
  contactedLine,
  formatContacted,
  OPPORTUNITY_KIND_LABEL,
  formatCooldownEnd,
  formatDateRange,
  formatTimeRange,
  leadItemIds,
  seriesLabel,
  formatCampaignViews,
  LEAD_NOTICE,
  formatScore,
  groupOpportunities,
  partnerWarning,
  scanSummary,
  splitByAge,
  rosterNote,
  SPEND_FORMULA,
  type Campaign,
  type Opportunity,
  type RadarLead,
} from "./radar";
import rawLeads from "../../contracts/mocks/radar_leads.json";

const campaigns = rawCampaigns as Campaign[];
const opportunities = rawOpportunities as Opportunity[];

describe("groupOpportunities", () => {
  it("nests each campaign's opportunities under it, the brand itself first, then competitors by score", () => {
    const { groups, orphans } = groupOpportunities(campaigns, opportunities);
    expect(groups.map((g) => g.campaign.brand)).toEqual(["Wolt", "Vodafone"]);
    expect(groups[0]!.opportunities.map((o) => o.brand)).toEqual(["Wolt", "Glovo", "Bolt Food"]);
    expect(groups[1]!.opportunities.map((o) => o.brand)).toEqual(["lidlromania", "Orange", "Digi"]);
    expect(orphans).toEqual([]);
  });

  it("sorts by score whatever order the backend sends", () => {
    const { groups } = groupOpportunities(campaigns, [...opportunities].reverse());
    expect(groups[0]!.opportunities.map((o) => o.brand)).toEqual(["Wolt", "Glovo", "Bolt Food"]);
  });

  it("groupOpportunities puts same_brand first", () => {
    const low = { ...opportunities[0]!, id: 60, brand: "Low", kind: "same_brand" as const, score: 0.01 };
    const high = { ...opportunities[1]!, id: 61, brand: "High", kind: "competitor" as const, score: 0.99 };
    const { groups } = groupOpportunities(campaigns, [high, low]);
    expect(groups[0]!.opportunities.map((o) => o.brand)).toEqual(["Low", "High"]);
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

describe("partnerWarning", () => {
  it("warns when the campaign brand is an ecosystem partner", () => {
    const o = {
      ...opportunities[0]!,
      kind: "competitor" as const,
      campaign_brand: "Acme",
      campaign_brand_is_partner: true,
    };
    expect(partnerWarning(o)).toBe(
      "Acme is an ecosystem partner: pitching a competitor against them puts the partnership at risk.",
    );
  });

  it("is null when pitching the partner brand itself", () => {
    const own = { ...opportunities[0]!, kind: "same_brand" as const, campaign_brand_is_partner: true };
    expect(partnerWarning(own)).toBeNull();
  });

  it("is null when the campaign brand is not a partner", () => {
    expect(partnerWarning({ ...opportunities[0]!, campaign_brand_is_partner: false })).toBeNull();
  });
});

describe("scanSummary", () => {
  it("reads the scan counts", () => {
    expect(scanSummary({ exposures_scanned: 42, campaigns: 3, opportunities: 7 })).toBe(
      "Scanned 42 exposures: 3 campaigns, 7 opportunities.",
    );
  });
});

describe("SPEND_FORMULA", () => {
  it("explains the spend estimate", () => {
    expect(SPEND_FORMULA).toBe(
      "Estimated by DealSeek from each creator's pricing (CPM × expected views, or a premium creator's base fee, × the brand factor), counted once per creator, summed.",
    );
  });

  it("does not claim a CPM-only formula", () => {
    expect(SPEND_FORMULA).toContain("base fee");
    expect(SPEND_FORMULA).not.toContain("median views of their last 10 posts");
  });
});

describe("labels", () => {
  it("names the opportunity kind, its Build button and the contact status", () => {
    expect(OPPORTUNITY_KIND_LABEL).toEqual({ same_brand: "This brand", competitor: "Competitor" });
    expect(BUILD_LABEL).toEqual({ same_brand: "Build pitch", competitor: "Build counter-campaign" });
    expect(CONTACT_STATUS_LABEL).toEqual({
      unverified: "Unverified",
      verified: "Verified",
      bounced: "Bounced",
      opted_out: "Opted out",
    });
  });
});

describe("formatCampaignViews", () => {
  it("marks follower-based views as an estimate", () => {
    const c = { ...campaigns[0]!, total_views: 150_000 };
    expect(formatCampaignViews({ ...c, views_estimated: true })).toBe("~150K views (estimate)");
    expect(formatCampaignViews({ ...c, views_estimated: false })).toBe("150K views");
    expect(formatCampaignViews({ ...c, views_estimated: null })).toBe("150K views");
  });
});

describe("LEAD_NOTICE", () => {
  it("says a lead is not a confirmed ad", () => {
    expect(LEAD_NOTICE).toBe("Not confirmed: no paid label");
  });
});


describe("formatCooldownEnd (#37)", () => {
  it("gives the end date and the days left", () => {
    expect(formatCooldownEnd("2026-12-15", 2)).toEqual({ date: "15 Dec 2026", left: "in 2 days" });
  });

  it("says today and in 1 day", () => {
    expect(formatCooldownEnd("2026-12-13", 0).left).toBe("today");
    expect(formatCooldownEnd("2026-12-14", 1)).toEqual({ date: "14 Dec 2026", left: "in 1 day" });
  });

  it("keeps the calendar day whatever the time zone", () => {
    expect(formatCooldownEnd("2027-01-01", 19).date).toBe("1 Jan 2027");
  });
});

describe("formatContacted (#160)", () => {
  const now = new Date("2026-12-13T15:00:00Z");
  it("counts local calendar days", () => {
    expect(formatContacted("2026-12-13T08:00:00Z", now, "UTC")).toBe("Contacted today");
    expect(formatContacted("2026-12-12T23:30:00Z", now, "UTC")).toBe("Contacted yesterday");
    expect(formatContacted("2026-12-11T09:30:00Z", now, "UTC")).toBe("Contacted 2 days ago");
    expect(formatContacted("2026-11-14T09:30:00Z", now, "UTC")).toBe("Contacted 29 days ago");
    expect(formatContacted("2026-11-11T09:30:00Z", now, "UTC")).toBe("Contacted on 11 Nov");
  });

  it("uses the given time zone's day", () => {
    // 23:30 UTC on 12 Dec is already 13 Dec in Bucharest.
    expect(formatContacted("2026-12-12T23:30:00Z", now, "Europe/Bucharest")).toBe("Contacted today");
  });

  it("joins the channel", () => {
    const outreach = {
      id: 1,
      brand: "Glovo",
      channel: "form" as const,
      action: "open_form" as const,
      created_at: "2026-12-11T09:30:00Z",
    };
    expect(contactedLine(outreach, now, "UTC")).toBe("Contacted 2 days ago · Contact form");
  });
});

describe("splitByAge (#166)", () => {
  const today = new Date("2026-12-13T10:00:00Z");
  const group = (brand: string, last_seen: string) => ({
    campaign: { ...campaigns[0]!, brand, last_seen },
    opportunities: [],
  });

  it("keeps campaigns up to 30 days old in recent, older ones in earlier, in order", () => {
    const { recent, earlier } = splitByAge(
      [
        group("A", "2026-12-12"),
        group("Old", "2026-10-19"),
        group("B", "2026-11-13"),
        group("C", "2026-11-12"),
      ],
      today,
    );
    expect(recent.map((g) => g.campaign.brand)).toEqual(["A", "B"]);
    expect(earlier.map((g) => g.campaign.brand)).toEqual(["Old", "C"]);
  });
});

describe("rosterNote (#166)", () => {
  const creator = campaigns[0]!.creators[0]!;
  const withCreators = (roster: boolean[]) => ({
    ...campaigns[0]!,
    creators: roster.map((is_roster, i) => ({ ...creator, creator_id: i, is_roster })),
  });

  it("counts the roster creators only in a mixed campaign", () => {
    expect(rosterNote(withCreators([true, false]))).toBe("1 roster creator");
    expect(rosterNote(withCreators([true, true, false]))).toBe("2 roster creators");
    expect(rosterNote(withCreators([false, false]))).toBeNull();
    expect(rosterNote(withCreators([true]))).toBeNull();
  });
});

describe("story series (#161)", () => {
  it("formats a series time range in Bucharest time", () => {
    expect(formatTimeRange("2026-12-11T21:02:57Z", "2026-12-11T21:31:10Z")).toBe("23:02–23:31");
  });

  it("counts the stories of a series", () => {
    expect(seriesLabel(4)).toBe("Story series · 4 stories");
  });

  it("lists every item of a lead, series included", () => {
    const [deco, fashion] = rawLeads as RadarLead[];
    expect(leadItemIds(deco!)).toEqual([501, 504, 505, 502]);
    expect(leadItemIds(fashion!)).toEqual([503]);
  });
});
