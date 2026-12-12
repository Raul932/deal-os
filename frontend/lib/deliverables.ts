/**
 * Deliverables (#131): what a creator's price buys. The price buys 1 post in the main format of
 * the creator's main platform; every other format costs a share of it (`backend/config/pricing.yaml`,
 * sent on each offer creator as `formats`). Euro figures go through `pricing.ts` only.
 */
import type { components } from "./types";

export type DeliverableFormat = components["schemas"]["FormatOption"]["format"];
export type FormatOption = components["schemas"]["FormatOption"];

/** The same labels as `_FORMAT_NAMES` in `backend/app/services/offers.py`. */
export const FORMAT_LABEL: Record<DeliverableFormat, string> = {
  youtube_integration: "YouTube integration",
  youtube_dedicated: "Dedicated YouTube video",
  youtube_short: "YouTube Short",
  tiktok_video: "TikTok video",
  instagram_reel: "Instagram Reel",
  instagram_story_set: "Instagram Story set",
  package: "Standard package",
};

/** Short names for the price build-up line: "1 integration + 1 Short". */
const FORMAT_SHORT: Record<DeliverableFormat, string> = {
  youtube_integration: "integration",
  youtube_dedicated: "dedicated video",
  youtube_short: "Short",
  tiktok_video: "TikTok video",
  instagram_reel: "Reel",
  instagram_story_set: "Story set",
  package: "package",
};

/** The backend's ceiling on one format's quantity (`CreatorEdit.deliverables`). */
export const MAX_QUANTITY = 10;

/** Quantities by format, as the offer state and the saved edits hold them. */
export type Quantities = Record<string, number>;

export interface PackageItem {
  format: DeliverableFormat;
  quantity: number;
}

/** One priced line of a package: the format's share of the creator price and how many. */
export interface PackageLine extends PackageItem {
  share: number;
}

/** A creator as far as its package goes: the formats it can deliver and the run's package. */
export interface PackageCreator {
  formats?: readonly FormatOption[];
  deliverables?: readonly PackageItem[];
}

/** "1 × YouTube integration, 1 × YouTube Short"; the order is the caller's. */
export function packageLine(items: readonly PackageItem[]): string {
  return items
    .filter((i) => i.quantity > 0)
    .map((i) => `${i.quantity} × ${FORMAT_LABEL[i.format]}`)
    .join(", ");
}

/** "1 integration + 1 Short": the build-up's reason for the deliverables line. */
export function packageWhy(items: readonly PackageItem[]): string {
  return items
    .filter((i) => i.quantity > 0)
    .map((i) => `${i.quantity} ${FORMAT_SHORT[i.format]}`)
    .join(" + ");
}

/** Only the formats with a quantity above 0. */
export function positive(quantities: Quantities | null | undefined): Quantities {
  const out: Quantities = {};
  for (const [format, quantity] of Object.entries(quantities ?? {})) {
    if (quantity > 0) out[format] = quantity;
  }
  return out;
}

/** The run's package as quantities; `{}` for a creator of an offer saved before deliverables. */
export function runPackage(c: PackageCreator): Quantities {
  return positive(Object.fromEntries((c.deliverables ?? []).map((d) => [d.format, d.quantity])));
}

/** Whether two packages hold the same quantities (formats at 0 ignored). */
export function samePackage(a: Quantities | undefined, b: Quantities | undefined): boolean {
  const x = positive(a);
  const y = positive(b);
  const keys = Object.keys(x);
  return keys.length === Object.keys(y).length && keys.every((k) => x[k] === y[k]);
}

/**
 * The package's priced lines, like `offers.package_of`: the formats with quantity > 0 in the
 * creator's `formats` order. A creator with no formats (an offer saved before deliverables)
 * has one standard package at the full price.
 */
export function packageLines(c: PackageCreator, quantities: Quantities): PackageLine[] {
  const formats = c.formats ?? [];
  if (formats.length === 0) return [{ format: "package", quantity: 1, share: 1 }];
  return formats
    .filter((f) => (quantities[f.format] ?? 0) > 0)
    .map((f) => ({ format: f.format, quantity: quantities[f.format] ?? 0, share: f.share }));
}

/** The format the creator's price buys one of: the run's one-line package. */
export function mainFormat(c: PackageCreator): DeliverableFormat | null {
  return c.deliverables?.[0]?.format ?? null;
}

/**
 * Sets one format's quantity, clamped to 0–`MAX_QUANTITY`. Null when nothing changes: a format
 * the creator cannot deliver, the same quantity, or a change that would empty the package.
 */
export function withQuantity(
  c: PackageCreator,
  quantities: Quantities,
  format: string,
  quantity: number,
): Quantities | null {
  if (!(c.formats ?? []).some((f) => f.format === format)) return null;
  const clamped = Math.min(MAX_QUANTITY, Math.max(0, Math.round(quantity)));
  if ((quantities[format] ?? 0) === clamped) return null;
  const next = positive({ ...quantities, [format]: clamped });
  return Object.keys(next).length === 0 ? null : next;
}
