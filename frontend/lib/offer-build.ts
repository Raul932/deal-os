/**
 * How an offer creator's price was built, as lines for the card: the base, the category
 * multiplier and where it comes from, and the partner discount. Display only: the figures
 * are the backend's `price_build`.
 */
import { categoryLabel } from "./creator-pricing";
import { formatViews } from "./creators";
import type { OfferCreator } from "./offer-state";
import { formatEur, toCents } from "./pricing";

export interface BuildLine {
  what: string;
  why: string;
  own: boolean;
}

/** `[]` for an offer saved before the build-up existed. */
export function buildLines(c: OfferCreator): BuildLine[] {
  const build = c.price_build;
  if (!build) return [];
  const lines: BuildLine[] = [];

  if (build.mode === "premium" || build.base_cpm_eur == null) {
    lines.push({ what: formatEur(toCents(build.base_eur)), why: "base fee", own: false });
  } else {
    lines.push({
      what: `${formatViews(c.median_views_10)} views × ${formatEur(toCents(build.base_cpm_eur))} CPM`,
      why: "views × CPM",
      own: false,
    });
  }

  if (build.category == null) {
    lines.push({ what: `× ${build.category_factor}`, why: "no category on the brief", own: false });
  } else {
    const own = build.factor_source === "creator";
    lines.push({
      what: `× ${build.category_factor} ${categoryLabel(build.category).toLowerCase()}`,
      why: own ? `${c.name}'s own rule` : "organization default",
      own,
    });
  }

  if (build.partner_factor !== 1) {
    lines.push({
      what: `× ${build.partner_factor} ecosystem partner`,
      why: "partner discount",
      own: false,
    });
  }
  return lines;
}
