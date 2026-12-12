import type { components } from "./types";

export type Campaign = components["schemas"]["Campaign"];
export type Opportunity = components["schemas"]["Opportunity"];

export interface CampaignGroup {
  campaign: Campaign;
  opportunities: Opportunity[];
}

const byScore = (a: Opportunity, b: Opportunity) => b.score - a.score;

/**
 * Each campaign with the competitors to pitch against it, best score first. Opportunities
 * whose campaign is not in the list are returned as `orphans`, so none is hidden.
 */
export function groupOpportunities(
  campaigns: readonly Campaign[],
  opportunities: readonly Opportunity[],
): { groups: CampaignGroup[]; orphans: Opportunity[] } {
  const groups = campaigns.map((campaign) => ({
    campaign,
    opportunities: opportunities.filter((o) => o.campaign_id === campaign.id).sort(byScore),
  }));
  const known = new Set(campaigns.map((c) => c.id));
  const orphans = opportunities.filter((o) => !known.has(o.campaign_id)).sort(byScore);
  return { groups, orphans };
}

export function formatScore(score: number): string {
  return `${Math.round(score * 100)}%`;
}

const DAY_MONTH = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});
const DAY_MONTH_YEAR = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** "10 Nov – 5 Dec 2026"; both years when the range crosses one. Dates are `YYYY-MM-DD`. */
export function formatDateRange(first: string, last: string): string {
  const from = new Date(`${first}T00:00:00Z`);
  const to = new Date(`${last}T00:00:00Z`);
  const sameYear = from.getUTCFullYear() === to.getUTCFullYear();
  const start = (sameYear ? DAY_MONTH : DAY_MONTH_YEAR).format(from);
  return `${start} – ${DAY_MONTH_YEAR.format(to)}`;
}

export const BUDGET_TIER_LABEL: Record<Opportunity["budget_tier"], string> = {
  low: "Low budget",
  mid: "Mid budget",
  high: "High budget",
};

export type ScanCounts = components["schemas"]["ScanCounts"];

/**
 * Off while `POST /api/radar/opportunities/{id}/build` is a stub that always answers offer 1
 * (#34): a Build button would show a fake counter-campaign as real. Flip it when #34 is live.
 */
export const RADAR_BUILD_LIVE = false;

/** How the backend estimates a campaign's spend (`graphs/radar.py`, `pricing.creator_price`). */
export const SPEND_FORMULA =
  "Estimate: each creator's price (median views of their last 10 posts ÷ 1000 × CPM), counted once per creator, summed.";

/** The warning for pitching a competitor of an ecosystem partner, or null. */
export function partnerWarning(o: Opportunity): string | null {
  if (!o.campaign_brand_is_partner) return null;
  return `${o.campaign_brand} is an ecosystem partner: pitching a competitor against them puts the partnership at risk.`;
}

export function scanSummary(c: ScanCounts): string {
  return `Scanned ${c.exposures_scanned} exposures: ${c.campaigns} campaigns, ${c.opportunities} opportunities.`;
}
