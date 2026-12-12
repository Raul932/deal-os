/**
 * Rules of the Deal Room's deal history (`GET /api/offers`): status counts, the filter and
 * search, the budget meter and the built time. No React here, so every rule is unit-tested.
 */
import { foldName } from "./brief-form";
import type { components } from "./types";

export type OfferSummary = components["schemas"]["OfferSummary"];
export type OfferStatus = OfferSummary["status"];
export type DealFilter = "all" | OfferStatus;

export const STATUSES: readonly OfferStatus[] = ["draft", "sent", "won", "lost"];

export const STATUS_LABEL: Record<OfferStatus, string> = {
  draft: "Draft",
  sent: "Sent",
  won: "Won",
  lost: "Lost",
};

/** How many deals each chip holds; `all` is every deal. */
export function statusCounts(deals: readonly OfferSummary[]): Record<DealFilter, number> {
  const counts: Record<DealFilter, number> = { all: deals.length, draft: 0, sent: 0, won: 0, lost: 0 };
  for (const deal of deals) counts[deal.status] += 1;
  return counts;
}

/** The deals under a chip whose brand contains the query, ignoring case and diacritics. */
export function filterDeals(
  deals: readonly OfferSummary[],
  filter: DealFilter,
  query: string,
): OfferSummary[] {
  const wanted = foldName(query);
  return deals.filter(
    (deal) => (filter === "all" || deal.status === filter) && foldName(deal.brand).includes(wanted),
  );
}

/** The share of the budget the total takes, 0–1 and capped at 1; null without a positive budget. */
export function budgetShare(totalEur: number, budgetEur: number | null | undefined): number | null {
  if (budgetEur == null || !(budgetEur > 0)) return null;
  return Math.min(1, Math.max(0, totalEur / budgetEur));
}

/** "Today 18:44" when built on the same local day as `now`, else "11 Dec". */
export function formatBuilt(iso: string, now: Date, timeZone?: string): string {
  const built = new Date(iso);
  const day = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
  if (day.format(built) === day.format(now)) {
    const time = new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    return `Today ${time.format(built)}`;
  }
  return new Intl.DateTimeFormat("en-GB", { timeZone, day: "numeric", month: "short" }).format(built);
}
