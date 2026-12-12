import type { Slot } from "./production";

export const PRICE_ERROR = "Enter a price above €0, with at most two decimals";

/**
 * A typed slot price in euros: digits with up to two decimals, "." or "," as the decimal mark,
 * above zero. Input parsing only: the backend prices and sums.
 */
export function parsePriceInput(
  text: string,
): { ok: true; valueEur: number } | { ok: false; error: string } {
  const trimmed = text.trim();
  if (!/^\d+([.,]\d{1,2})?$/.test(trimmed)) return { ok: false, error: PRICE_ERROR };
  const valueEur = Number(trimmed.replace(",", "."));
  return valueEur > 0 ? { ok: true, valueEur } : { ok: false, error: PRICE_ERROR };
}

const REVIEWABLE: ReadonlySet<Slot["status"]> = new Set(["draft", "approved", "rejected"]);

/** Only slots not yet in the Vault can be approved, rejected or re-priced. */
export function canReview(status: Slot["status"]): boolean {
  return REVIEWABLE.has(status);
}

export function approvedCount(slots: readonly Slot[]): number {
  return slots.filter((s) => s.status === "approved").length;
}

export function slotNoun(n: number): "slot" | "slots" {
  return n === 1 ? "slot" : "slots";
}
