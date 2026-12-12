/**
 * How an audience reads on screen: shares as whole percents, the top age band and country as
 * chips, and where the audience came from (verified, or an estimate with its confidence).
 */
import type { components } from "./types";

export type Audience = components["schemas"]["Audience"];

/** The backend's age bands, in display order. */
export const AGE_BANDS = ["13-17", "18-24", "25-34", "35+"] as const;

export function formatShare(share: number): string {
  return `${Math.round(share * 100)}%`;
}

/** `"18-24"` → `"18–24"`. */
export function bandLabel(band: string): string {
  return band.replace("-", "–");
}

/** The estimate's leftover bucket (`OTHER` country, `other` language): never a top pick. */
function isOther(key: string): boolean {
  return key.toLowerCase() === "other";
}

/** `"OTHER"` → `"Other"`; any other key as it is. */
export function shareLabel(key: string): string {
  return isOther(key) ? "Other" : key;
}

/**
 * Largest share first; equal shares by key, so the order never flickers. The leftover bucket
 * goes last however large it is: it is a remainder, not a place.
 */
export function sortedShares(shares: Record<string, number> | null | undefined): [string, number][] {
  return Object.entries(shares ?? {}).sort(
    ([ka, a], [kb, b]) => Number(isOther(ka)) - Number(isOther(kb)) || b - a || ka.localeCompare(kb),
  );
}

/** The `count` largest named shares, then everything else summed into one `OTHER` row. */
export function topShares(
  shares: Record<string, number> | null | undefined,
  count: number,
): [string, number][] {
  const named = sortedShares(shares).filter(([key]) => !isOther(key));
  const rest = Object.entries(shares ?? {})
    .filter(([key]) => !named.slice(0, count).some(([kept]) => kept === key))
    .reduce((sum, [, share]) => sum + share, 0);
  return rest > 0 ? [...named.slice(0, count), ["OTHER", rest]] : named.slice(0, count);
}

/** Up to two chips: the top age band, then the top country. */
export function audienceChips(audience: Audience): string[] {
  const chips: string[] = [];
  const [band] = sortedShares(audience.age_band_shares);
  if (band) chips.push(`${bandLabel(band[0])} · ${formatShare(band[1])}`);
  const [country] = sortedShares(audience.country_shares);
  if (country && !isOther(country[0])) chips.push(`${country[0]} ${formatShare(country[1])}`);
  return chips;
}

export type ConfidenceLevel = "High" | "Medium" | "Low";

export function confidenceLevel(confidence: number | null | undefined): ConfidenceLevel | null {
  if (confidence === null || confidence === undefined) return null;
  if (confidence >= 0.7) return "High";
  if (confidence >= 0.4) return "Medium";
  return "Low";
}

export function sourceLabel(audience: Audience): string {
  if (audience.source === "verified") {
    return audience.verified_via === "import" ? "Verified (imported)" : "Verified audience";
  }
  const level = confidenceLevel(audience.confidence);
  return level ? `Estimated · ${level} confidence` : "Estimated";
}

/** Sentiment from -1 to 1 as a word: Positive above 0.2, Negative below -0.2, else Mixed. */
export function sentimentLabel(sentiment: number | null | undefined): string | null {
  if (sentiment === null || sentiment === undefined) return null;
  if (sentiment > 0.2) return "Positive";
  if (sentiment < -0.2) return "Negative";
  return "Mixed";
}
