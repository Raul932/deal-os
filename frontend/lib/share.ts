/**
 * The client view of an offer (`/share/{token}`): how its lines read on the printable sheet.
 * Figures are the backend's; nothing here adds up euros.
 */
import { bandLabel, formatShare, sortedShares } from "./audience";
import type { components } from "./types";

export type SharedOffer = components["schemas"]["SharedOffer"];
export type SharedCreator = components["schemas"]["SharedCreator"];
export type SharedSlot = components["schemas"]["SharedSlot"];

/** "18–24 50% · RO 98% · estimated": the top age band and country, and where they came from. */
export function audienceLine(audience: SharedCreator["audience"]): string | null {
  if (!audience) return null;
  const parts: string[] = [];
  const [band] = sortedShares(audience.age_band_shares);
  if (band) parts.push(`${bandLabel(band[0])} ${formatShare(band[1])}`);
  const [country] = sortedShares(audience.country_shares);
  if (country && country[0].toLowerCase() !== "other") parts.push(`${country[0]} ${formatShare(country[1])}`);
  parts.push(audience.source === "verified" ? "verified" : "estimated");
  return parts.join(" · ");
}

/** "Format · 2 more" under the first concept's title; just the format with one concept. */
export function conceptNote(concepts: SharedCreator["concepts"]): string | null {
  const [first] = concepts;
  if (!first) return null;
  const more = concepts.length - 1;
  return more > 0 ? `${first.format} · ${more} more` : first.format;
}

/** "RO, ages 13–17, 18–24": who the brief targets; null when it names neither. */
export function targetLine(offer: Pick<SharedOffer, "target_countries" | "target_age_bands">): string | null {
  const parts: string[] = [];
  if (offer.target_countries.length > 0) parts.push(offer.target_countries.join(", "));
  if (offer.target_age_bands.length > 0) parts.push(`ages ${offer.target_age_bands.map(bandLabel).join(", ")}`);
  return parts.length > 0 ? parts.join(", ") : null;
}

/** The brand-safety promise; null when the offer names no competitor. */
export function cooldownLine(offer: Pick<SharedOffer, "competitors" | "cooldown_days">): string | null {
  if (offer.competitors.length === 0) return null;
  return `Every creator in this offer is free of paid work for ${listWords(offer.competitors)} in the last ${offer.cooldown_days} days.`;
}

/** "A", "A and B", "A, B and C". */
function listWords(words: readonly string[]): string {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

const DATE = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Bucharest",
});

/** "12 Dec 2026", in Romanian time so the server and the client agree. */
export function sheetDate(iso: string): string {
  return DATE.format(new Date(iso));
}
