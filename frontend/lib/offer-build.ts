/**
 * How an offer creator's price was built, as lines for the card: the base, the category
 * multiplier and where it comes from, the partner discount, the deliverables beyond the default
 * package and one line per deal term set (#131). Display only: the figures are the backend's
 * `price_build`, the package total is the card's price before the terms, and the term factors
 * are the backend's `term_options`.
 */
import { categoryLabel } from "./creator-pricing";
import { formatViews } from "./creators";
import type { TermLine } from "./deal-terms";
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

/** One line per set deal term (#131): "× 1.3 exclusivity, 3 months", why "deal term". */
export function termBuildLines(terms: readonly TermLine[]): BuildLine[] {
  return terms.map((t) => ({ what: `× ${t.factor} ${t.label.toLowerCase()}`, why: "deal term", own: false }));
}

/**
 * With `pkg` not the run's package, a line "× 1.25 deliverables = €4,375.00", the sum of the
 * shares times their quantities; then one line per set term in `terms`. An offer saved before
 * the build-up existed shows the term lines only.
 */
export function buildLines(c: OfferCreator, pkg?: PackageOnScreen, terms: readonly TermLine[] = []): BuildLine[] {
  const build = c.price_build;
  if (!build) return termBuildLines(terms);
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
  lines.push(...termBuildLines(terms));
  return lines;
}
