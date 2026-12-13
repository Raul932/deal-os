import { formatViews } from "./creators";
import { toCents } from "./pricing";
import { formatEurWhole } from "./production";
import type { components } from "./types";

export type Campaign = components["schemas"]["Campaign"];
export type Opportunity = components["schemas"]["Opportunity"];
export type BrandContact = components["schemas"]["BrandContact"];
export type ContactStatus = BrandContact["status"];
export type RadarLead = components["schemas"]["RadarLead"];
export type LeadEvidence = components["schemas"]["LeadEvidence"];
export type ScorePart = components["schemas"]["ScorePart"];

export const PLATFORM_LABEL: Record<string, string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

/** What every unconfirmed lead says first: the ad is suspected, never proven (#114). */
export const LEAD_NOTICE = "Not confirmed: no paid label";

/** A campaign's views; follower-based Instagram estimates are marked as such (#114). */
export function formatCampaignViews(c: Campaign): string {
  if (c.total_views == null) return "Views unknown";
  const views = `${formatViews(c.total_views)} views`;
  return c.views_estimated ? `~${views} (estimate)` : views;
}

export interface CampaignGroup {
  campaign: Campaign;
  opportunities: Opportunity[];
}

/** The campaign brand itself (`same_brand`) first, then the rest by best score. */
const byScore = (a: Opportunity, b: Opportunity) =>
  Number(b.kind === "same_brand") - Number(a.kind === "same_brand") || b.score - a.score;

/**
 * Each campaign with its opportunities: the campaign brand itself first, then the
 * competitors to pitch against it, best score first. Opportunities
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

/** Campaigns whose last post is more than this many days old go under "Earlier" (#166). */
export const EARLIER_AFTER_DAYS = 30;

/**
 * Splits the feed into recent campaigns and those whose last post is more than
 * `EARLIER_AFTER_DAYS` days before `today` (UTC days). Both keep the given order (#166).
 */
export function splitByAge(
  groups: readonly CampaignGroup[],
  today: Date,
): { recent: CampaignGroup[]; earlier: CampaignGroup[] } {
  const todayUtc = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
  const cutoff = todayUtc - EARLIER_AFTER_DAYS * DAY_MS;
  const recent: CampaignGroup[] = [];
  const earlier: CampaignGroup[] = [];
  for (const g of groups) {
    (Date.parse(`${g.campaign.last_seen}T00:00:00Z`) < cutoff ? earlier : recent).push(g);
  }
  return { recent, earlier };
}

/** "N roster creator(s)" when a campaign mixes roster and outside creators; else null (#166). */
export function rosterNote(c: Campaign): string | null {
  const roster = c.creators.filter((cr) => cr.is_roster).length;
  if (roster === 0 || roster === c.creators.length) return null;
  return `${roster} roster ${roster === 1 ? "creator" : "creators"}`;
}

export function formatScore(score: number): string {
  return `${Math.round(score * 100)}%`;
}

/** The score's parts, most points first; equal parts keep the backend's order (#158). */
export function sortedParts(parts: readonly ScorePart[]): ScorePart[] {
  return [...parts].sort((a, b) => b.points - a.points);
}

/** A part's share of the score in whole percentage points, e.g. "+15" (#158). */
export function formatPoints(points: number): string {
  return `+${Math.round(points * 100)}`;
}

/** The opportunity's budget: unknown, the campaign's estimated spend, or the tier floor (#158). */
export function budgetLabel(o: Opportunity): string {
  if (o.est_budget_eur == null) return "Budget unknown";
  const eur = formatEurWhole(toCents(o.est_budget_eur));
  return o.budget_is_floor ? `~${eur} budget floor (estimate)` : `~${eur} budget (estimate)`;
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

export const OPPORTUNITY_KIND_LABEL: Record<Opportunity["kind"], string> = {
  same_brand: "This brand",
  competitor: "Competitor",
};

export const BUILD_LABEL: Record<Opportunity["kind"], string> = {
  same_brand: "Build pitch",
  competitor: "Build counter-campaign",
};

export const CONTACT_STATUS_LABEL: Record<ContactStatus, string> = {
  unverified: "Unverified",
  verified: "Verified",
  bounced: "Bounced",
  opted_out: "Opted out",
};

export const CONTACT_KIND_LABEL: Record<BrandContact["kind"], string> = {
  generic: "Generic",
  person: "Person",
  agency: "Agency",
};

/** A bounced or opted-out contact is never shown or written to again. */
export function isContactUsable(c: BrandContact | null | undefined): c is BrandContact {
  return !!c && c.status !== "bounced" && c.status !== "opted_out";
}

export type ScanCounts = components["schemas"]["ScanCounts"];

/**
 * How the backend estimates a campaign's spend. Worded to hold for every pricing method
 * (`pricing.creator_price`): the response carries no per-creator basis, so no one formula is claimed.
 */
export const SPEND_FORMULA =
  "Estimated by DealSeek from each creator's pricing (CPM × expected views, or a premium creator's base fee, × the brand factor), counted once per creator, summed.";

/** How the floor works when no creator of the campaign has a known price (#158). */
export const SPEND_FLOOR_NOTE =
  "No creator in this campaign has known views, followers or a fixed fee, so DealSeek shows the minimum spend for the brand's budget tier. It is a floor, not a measured spend.";

/** The warning for pitching a competitor of an ecosystem partner, or null. */
export function partnerWarning(o: Opportunity): string | null {
  if (!o.campaign_brand_is_partner || o.kind === "same_brand") return null;
  return `${o.campaign_brand} is an ecosystem partner: pitching a competitor against them puts the partnership at risk.`;
}

export function scanSummary(c: ScanCounts): string {
  return `Scanned ${c.exposures_scanned} exposures: ${c.campaigns} campaigns, ${c.opportunities} opportunities.`;
}

export type Cooldown = components["schemas"]["Cooldown"];

const COOLDOWN_DATE = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** A cooldown's end (#37): `{date: "15 Dec 2026", left: "in 2 days"}`; "today" when it ends today. */
export function formatCooldownEnd(ends_at: string, days_left: number): { date: string; left: string } {
  // A calendar date with no time: read and printed in UTC so no time zone shifts the day.
  const date = COOLDOWN_DATE.format(new Date(`${ends_at.slice(0, 10)}T00:00:00Z`));
  const left = days_left <= 0 ? "today" : days_left === 1 ? "in 1 day" : `in ${days_left} days`;
  return { date, left };
}

export type BrandOutreach = components["schemas"]["BrandOutreach"];
export type OutreachCreate = components["schemas"]["OutreachCreate"];

/** How a contact is reached (#160): the medium, inferred by the backend from the value. */
export const CONTACT_CHANNEL_LABEL: Record<BrandContact["channel"], string> = {
  email: "Email",
  form: "Contact form",
  phone: "Phone",
};

const DAY_MS = 86_400_000;

/**
 * When the brand was last contacted (#160), counted in local calendar days: "Contacted today",
 * "Contacted yesterday", "Contacted 2 days ago", and from 30 days on "Contacted on 11 Dec".
 */
export function formatContacted(iso: string, now: Date, timeZone?: string): string {
  const at = new Date(iso);
  const day = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  const days = Math.round((Date.parse(day.format(now)) - Date.parse(day.format(at))) / DAY_MS);
  if (days <= 0) return "Contacted today";
  if (days === 1) return "Contacted yesterday";
  if (days < 30) return `Contacted ${days} days ago`;
  return `Contacted on ${new Intl.DateTimeFormat("en-GB", { timeZone, day: "numeric", month: "short" }).format(at)}`;
}

/** "Contacted 2 days ago · Email": the outreach line on the Radar card and the offer header. */
export function contactedLine(outreach: BrandOutreach, now: Date, timeZone?: string): string {
  return `${formatContacted(outreach.created_at, now, timeZone)} · ${CONTACT_CHANNEL_LABEL[outreach.channel]}`;
}

const LOCAL_TIME = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/Bucharest",
});

/** "23:02–23:31": a story series' first and last story, in local (Bucharest) time (#161). */
export function formatTimeRange(first: string, last: string): string {
  return `${LOCAL_TIME.format(new Date(first))}–${LOCAL_TIME.format(new Date(last))}`;
}

/** "Story series · 4 stories": a creator's stories for one brand on one day (#161). */
export function seriesLabel(count: number): string {
  return `Story series · ${count} stories`;
}

/** Every content item of a lead, a series' stories included: what Confirm and Dismiss send. */
export function leadItemIds(lead: RadarLead): number[] {
  return lead.evidence.flatMap((e) => e.content_item_ids);
}
