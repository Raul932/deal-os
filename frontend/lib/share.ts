/**
 * The client view of an offer (`/share/{token}`): how its lines read on the printable sheet.
 * Figures are the backend's; nothing here adds up euros.
 */
import { bandLabel, formatShare, sortedShares } from "./audience";
import { toCents } from "./pricing";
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

// --- The client's answer (#131) --------------------------------------------------------------

export type ClientAnswer = components["schemas"]["ClientAnswer"];
export type AnswerKind = ClientAnswer["kind"];
export type AcceptTier = NonNullable<ClientAnswer["tier"]>;
export type AnswerBody = components["schemas"]["ClientAnswerRequest"];

/** What an accept takes, as the client reads it. */
export const TIER_NAME: Record<AcceptTier, string> = {
  tier1: "Creators only",
  tier2: "Creators and Tier 2 extras",
};

const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/Bucharest",
});

/** "12 Dec 2026, 15:20", in Romanian time so the server and the client agree. */
export function sheetDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

/** "Accepted by Maria Enache · 12 Dec 2026, 15:20" or "You asked for changes · …". */
export function answerHeadline(answer: ClientAnswer): string {
  const when = sheetDateTime(answer.at);
  return answer.kind === "accepted" ? `Accepted by ${answer.name} · ${when}` : `You asked for changes · ${when}`;
}

/**
 * The body of `POST /api/share/{token}/answer`: the name trimmed, an empty note left out, and for
 * an accept the tier ("tier1" unless the offer has Tier 2 extras and they were chosen) and the
 * total the page showed for it, in cents: the backend refuses (409) an accept whose offer changed.
 */
export function answerBody(
  kind: AnswerKind,
  fields: { name: string; note: string; tier: AcceptTier },
  hasTier2: boolean,
  shownTotalEur: number,
): AnswerBody {
  const note = fields.note.trim();
  const body: AnswerBody = { kind, name: fields.name.trim(), note: note === "" ? null : note };
  if (kind === "accepted") {
    body.tier = hasTier2 ? fields.tier : "tier1";
    body.shown_total_cents = toCents(shownTotalEur);
  }
  return body;
}
