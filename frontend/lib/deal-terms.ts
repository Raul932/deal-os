/**
 * Deal terms (#131): exclusivity by length, usage rights and peak season. Each term set on a deal
 * multiplies every creator's price by its factor; slots, owned events and catalog tracks are not
 * surcharged. The factors come from the backend (`Offer.term_options`, from
 * `config/pricing.yaml`); `termLines` gives the same labels in the same order as
 * `pricing.term_lines` in `backend/app/services/pricing.py`.
 */
import type { components } from "./types";

export type DealTerms = components["schemas"]["DealTerms"];
export type Exclusivity = DealTerms["exclusivity"];
export type TermOptions = components["schemas"]["TermOptions"];
export type TermLine = components["schemas"]["TermLine"];

/** No term set: how every offer starts, and how an offer saved before terms loads. */
export const NO_TERMS: DealTerms = { exclusivity: "none", usage_rights: false, peak_season: false };

export const EXCLUSIVITY_LENGTHS: readonly Exclude<Exclusivity, "none">[] = ["3_months", "6_months"];

/** "3_months" → "3 months". */
export function exclusivityName(length: Exclude<Exclusivity, "none">): string {
  return length.replace("_", " ");
}

/** The offer's saved terms; none set when the offer carries none. */
export function savedTerms(offer: { terms?: DealTerms | null }): DealTerms {
  return offer.terms ?? NO_TERMS;
}

/**
 * The set terms with their factors, in the backend's order: "Exclusivity, 3 months", "Usage
 * rights", "Peak season". `[]` with no options (nothing to price them with).
 */
export function termLines(terms: DealTerms, options: TermOptions | null | undefined): TermLine[] {
  if (!options) return [];
  const lines: TermLine[] = [];
  if (terms.exclusivity !== "none") {
    const factor = options.exclusivity[terms.exclusivity];
    if (factor !== undefined) {
      lines.push({ label: `Exclusivity, ${exclusivityName(terms.exclusivity)}`, factor });
    }
  }
  if (terms.usage_rights) lines.push({ label: "Usage rights", factor: options.usage_rights });
  if (terms.peak_season) lines.push({ label: "Peak season", factor: options.peak_season });
  return lines;
}

/** The factors of the set terms: the multipliers on every creator's price. */
export function termFactors(terms: DealTerms, options: TermOptions | null | undefined): number[] {
  return termLines(terms, options).map((line) => line.factor);
}

export function sameTerms(a: DealTerms, b: DealTerms): boolean {
  return a.exclusivity === b.exclusivity && a.usage_rights === b.usage_rights && a.peak_season === b.peak_season;
}
