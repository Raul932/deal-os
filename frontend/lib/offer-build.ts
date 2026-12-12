/**
 * How an offer creator's price was built, as lines for the card: the base, the category
 * multiplier and where it comes from, the partner discount, and the deliverables beyond the
 * default package (#131). Display only: the figures are the backend's `price_build`, and the
 * package total is the card's price.
 */
import { categoryLabel } from "./creator-pricing";
import { formatViews } from "./creators";
import { packageLines, packageWhy, runPackage, samePackage, type Quantities } from "./deliverables";
import type { OfferCreator } from "./offer-state";
import { formatEur, toCents } from "./pricing";

export interface BuildLine {
  what: string;
  why: string;
  own: boolean;
}

/** The package on screen and what it costs, for the deliverables line. */
export interface PackageOnScreen {
  quantities: Quantities;
  totalCents: number;
}

/**
 * `[]` for an offer saved before the build-up existed. With `pkg` not the run's package, a last
 * line "× 1.25 deliverables = €4,375.00", the sum of the shares times their quantities.
 */
export function buildLines(c: OfferCreator, pkg?: PackageOnScreen): BuildLine[] {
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

  if (pkg && !samePackage(pkg.quantities, runPackage(c))) {
    const items = packageLines(c, pkg.quantities);
    // Shares are quarters, halves and wholes: the float sum is exact; two decimals at most.
    const factor = Number(items.reduce((sum, i) => sum + i.share * i.quantity, 0).toFixed(2));
    lines.push({
      what: `× ${factor} deliverables = ${formatEur(pkg.totalCents)}`,
      why: packageWhy(items),
      own: false,
    });
  }
  return lines;
}
