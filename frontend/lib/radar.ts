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
