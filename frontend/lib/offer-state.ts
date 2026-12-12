import { creatorPriceCents, offerPriceCents, offerTotalCents, toCents } from "./pricing";
import type { components } from "./types";

export type Offer = components["schemas"]["Offer"];
export type OfferCreator = components["schemas"]["OfferCreator"];
export type Slot = components["schemas"]["Slot"];
export type InternalAsset = components["schemas"]["InternalAsset"];
/** The edits saved on the offer (`PATCH /api/offers/{id}`), keyed by creator id. */
export type SavedEdits = Offer["edits"];

/** Tier 1: creators. Tier 2: the same creators plus Vault slots and owned events. */
export type Tier = 1 | 2;

/** One editable creator on screen: the run's values, overlaid with the saved edits, then changed. */
export interface CreatorEdit {
  included: boolean;
  cpmEur: number;
  /** The base fee of a base-fee creator (`price_build.mode === "premium"`); null for a CPM one. */
  feeEur: number | null;
}

/** Keyed by `creator_id`; holds the editable (non-blocked) Tier 1 creators only. */
export interface OfferState {
  creators: Record<number, CreatorEdit>;
}

export type OfferAction =
  | { type: "toggle"; id: number }
  | { type: "setCpm"; id: number; cpmEur: number }
  | { type: "resetCpm"; id: number }
  | { type: "setFee"; id: number; feeEur: number }
  | { type: "resetFee"; id: number }
  /** Back to the last save. */
  | { type: "resetAll" }
  /** Back to the run's offer, edits dropped (saved only with Save). */
  | { type: "clearEdits" };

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

/**
 * Priced from a base fee: the slider moves the fee and the price is fee × the run's multipliers.
 * An offer saved before price build-ups existed has no `price_build`: it stays on CPM, whatever
 * its `pricing_mode`, as the backend's edit rules do.
 */
export function isFeePriced(c: OfferCreator): boolean {
  return c.price_build?.mode === "premium";
}

/** The run's fee of a base-fee creator; null for a CPM one. */
function runFee(c: OfferCreator): number | null {
  return isFeePriced(c) && c.price_build ? c.price_build.base_eur : null;
}

/** The run's values only, as the backend built the offer. */
export function runState(offer: Offer): OfferState {
  const creators: Record<number, CreatorEdit> = {};
  for (const c of splitCreators(offer).editable) {
    creators[c.creator_id] = { included: c.included, cpmEur: c.cpm_eur, feeEur: runFee(c) };
  }
  return { creators };
}

/** The offer as last saved: the run's values overlaid with `offer.edits`. */
export function initialState(offer: Offer): OfferState {
  const creators: Record<number, CreatorEdit> = {};
  for (const c of splitCreators(offer).editable) {
    const saved = offer.edits[String(c.creator_id)];
    const fee = runFee(c);
    creators[c.creator_id] = {
      included: saved?.included ?? c.included,
      cpmEur: saved?.cpm_eur ?? c.cpm_eur,
      feeEur: fee === null ? null : (saved?.fee_eur ?? fee),
    };
  }
  return { creators };
}

const sameEdit = (a: CreatorEdit | undefined, b: CreatorEdit | undefined) =>
  a?.included === b?.included && a?.cpmEur === b?.cpmEur && a?.feeEur === b?.feeEur;

/** How many creators differ from the last save. */
export function unsavedCount(offer: Offer, state: OfferState): number {
  const saved = initialState(offer).creators;
  return Object.keys(state.creators).filter((id) => !sameEdit(state.creators[Number(id)], saved[Number(id)]))
    .length;
}

/** The body of a save: only the creators that differ from the run, keyed by creator id. */
export function editsBody(offer: Offer, state: OfferState): SavedEdits {
  const body: SavedEdits = {};
  for (const c of splitCreators(offer).editable) {
    const edit = state.creators[c.creator_id];
    if (!edit) continue;
    const fee = runFee(c);
    const feeChanged = fee !== null && edit.feeEur !== null && edit.feeEur !== fee;
    const cpmChanged = fee === null && edit.cpmEur !== c.cpm_eur;
    if (edit.included === c.included && !feeChanged && !cpmChanged) continue;
    body[String(c.creator_id)] = feeChanged
      ? { included: edit.included, fee_eur: edit.feeEur }
      : cpmChanged
        ? { included: edit.included, cpm_eur: edit.cpmEur }
        : { included: edit.included };
  }
  return body;
}

/** Whether the screen differs from the run's offer (saved edits included). */
export function differsFromRun(offer: Offer, state: OfferState): boolean {
  return Object.keys(editsBody(offer, state)).length > 0;
}

function original(offer: Offer, id: number): OfferCreator | undefined {
  return splitCreators(offer).editable.find((c) => c.creator_id === id);
}

export function offerReducer(offer: Offer) {
  return (state: OfferState, action: OfferAction): OfferState => {
    if (action.type === "resetAll") return initialState(offer);
    if (action.type === "clearEdits") return runState(offer);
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
      case "setFee":
        if (edit.feeEur === null || edit.feeEur === action.feeEur) return state;
        next = { ...edit, feeEur: action.feeEur };
        break;
      case "resetFee":
        if (edit.feeEur === runFee(source)) return state;
        next = { ...edit, feeEur: runFee(source) };
        break;
    }
    return { creators: { ...state.creators, [action.id]: next } };
  };
}

/**
 * The backend's price at the run's values; an edited fee as `offer_price` with the run's
 * multipliers; an edited CPM as `creator_price`.
 */
export function priceCents(offer: Offer, state: OfferState, id: number): number {
  const source = original(offer, id) ?? offer.excluded.find((c) => c.creator_id === id);
  if (!source) return 0;
  const fee = state.creators[id]?.feeEur ?? null;
  const build = source.price_build;
  if (build && isFeePriced(source) && fee !== null && fee !== build.base_eur) {
    return offerPriceCents(fee, build.category_factor, build.partner_factor);
  }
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

/**
 * What adding a Bench creator leaves of the budget: budget − (Tier 1 total + its price), in
 * cents; negative when it goes over. Null when the brief states no budget.
 */
export function benchEffectCents(offer: Offer, state: OfferState, id: number): number | null {
  const { budgetCents, totalCents } = totals(offer, state, 1);
  if (budgetCents === null) return null;
  return budgetCents - (totalCents + priceCents(offer, state, id));
}
