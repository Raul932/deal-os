import { creatorPriceCents, offerTotalCents, toCents } from "./pricing";
import type { components } from "./types";

export type Offer = components["schemas"]["Offer"];
export type OfferCreator = components["schemas"]["OfferCreator"];
export type Slot = components["schemas"]["Slot"];
export type InternalAsset = components["schemas"]["InternalAsset"];

/** Tier 1: creators. Tier 2: the same creators plus Vault slots and owned events. */
export type Tier = 1 | 2;

/** One editable creator's local edits. Edits are never saved: a reload starts from the offer. */
export interface CreatorEdit {
  included: boolean;
  cpmEur: number;
}

/** Keyed by `creator_id`; holds the editable (non-blocked) Tier 1 creators only. */
export interface OfferState {
  creators: Record<number, CreatorEdit>;
}

export type OfferAction =
  | { type: "toggle"; id: number }
  | { type: "setCpm"; id: number; cpmEur: number }
  | { type: "resetCpm"; id: number }
  | { type: "resetAll" };

export interface Totals {
  tier: Tier;
  totalCents: number;
  includedCount: number;
  editableCount: number;
  /** Both null when the brief states no budget. `remainingCents` < 0 means over budget. */
  budgetCents: number | null;
  remainingCents: number | null;
}

/** Hard-blocked, or ruled out by the brief: never toggleable, never in the total. */
export function isBlocked(c: OfferCreator, offer: Offer): boolean {
  return (
    c.severity === "hard_block" || offer.excluded.some((x) => x.creator_id === c.creator_id)
  );
}

/** Editable Tier 1 creators in offer order; blocked ones from Tier 1 then `excluded`, once each. */
export function splitCreators(offer: Offer): { editable: OfferCreator[]; blocked: OfferCreator[] } {
  const editable: OfferCreator[] = [];
  const blocked: OfferCreator[] = [];
  const seen = new Set<number>();
  for (const c of offer.tier1.creators) {
    if (!isBlocked(c, offer)) {
      editable.push(c);
    } else if (!seen.has(c.creator_id)) {
      seen.add(c.creator_id);
      blocked.push(c);
    }
  }
  for (const c of offer.excluded) {
    if (!seen.has(c.creator_id)) {
      seen.add(c.creator_id);
      blocked.push(c);
    }
  }
  return { editable, blocked };
}

export function initialState(offer: Offer): OfferState {
  const creators: Record<number, CreatorEdit> = {};
  for (const c of splitCreators(offer).editable) {
    creators[c.creator_id] = { included: c.included, cpmEur: c.cpm_eur };
  }
  return { creators };
}

function original(offer: Offer, id: number): OfferCreator | undefined {
  return splitCreators(offer).editable.find((c) => c.creator_id === id);
}

export function offerReducer(offer: Offer) {
  return (state: OfferState, action: OfferAction): OfferState => {
    if (action.type === "resetAll") return initialState(offer);
    const edit = state.creators[action.id];
    const source = original(offer, action.id);
    if (!edit || !source) return state;
    let next: CreatorEdit;
    switch (action.type) {
      case "toggle":
        next = { ...edit, included: !edit.included };
        break;
      case "setCpm":
        if (edit.cpmEur === action.cpmEur) return state;
        next = { ...edit, cpmEur: action.cpmEur };
        break;
      case "resetCpm":
        if (edit.cpmEur === source.cpm_eur) return state;
        next = { ...edit, cpmEur: source.cpm_eur };
        break;
    }
    return { creators: { ...state.creators, [action.id]: next } };
  };
}

/** The backend's price at the offer CPM, else the same formula on the edited CPM. */
export function priceCents(offer: Offer, state: OfferState, id: number): number {
  const source = original(offer, id) ?? offer.excluded.find((c) => c.creator_id === id);
  if (!source) return 0;
  const cpm = state.creators[id]?.cpmEur ?? source.cpm_eur;
  return cpm === source.cpm_eur
    ? toCents(source.price_eur)
    : creatorPriceCents(source.median_views_10, cpm);
}

/** Tier 2's Vault slots and owned events, at the prices the backend set. Never edited. */
export function tier2ExtrasCents(offer: Offer): number {
  return offerTotalCents([
    ...offer.tier2.slots.map((s) => s.value_eur),
    ...offer.tier2.internal_assets.map((a) => a.price_eur),
  ]);
}

/** The edited creators' total; on Tier 2 plus its slots and events, as the backend sums them. */
export function totals(offer: Offer, state: OfferState, tier: Tier = 1): Totals {
  let totalCents = tier === 2 ? tier2ExtrasCents(offer) : 0;
  let includedCount = 0;
  const ids = Object.keys(state.creators).map(Number);
  for (const id of ids) {
    if (state.creators[id]?.included) {
      totalCents += priceCents(offer, state, id);
      includedCount += 1;
    }
  }
  const budget = offer.parsed_brief.budget_eur;
  const budgetCents = budget === null || budget === undefined ? null : toCents(budget);
  return {
    tier,
    totalCents,
    includedCount,
    editableCount: ids.length,
    budgetCents,
    remainingCents: budgetCents === null ? null : budgetCents - totalCents,
  };
}

export function isEdited(offer: Offer, state: OfferState): boolean {
  return splitCreators(offer).editable.some((c) => {
    const edit = state.creators[c.creator_id];
    return edit !== undefined && (edit.included !== c.included || edit.cpmEur !== c.cpm_eur);
  });
}
