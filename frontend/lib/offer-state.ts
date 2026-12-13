import {
  packageLines,
  positive,
  runPackage,
  samePackage,
  withQuantity,
  type Quantities,
} from "./deliverables";
import { NO_TERMS, sameTerms, savedTerms, termFactors, type DealTerms } from "./deal-terms";
import {
  applyTermsCents,
  creatorPriceCents,
  effectiveCpmCents,
  isHighCpm,
  offerPriceCents,
  offerTotalCents,
  packagePosts,
  packageTotalCents,
  packageViews,
  toCents,
} from "./pricing";
import type { components } from "./types";

export type Offer = components["schemas"]["Offer"];
export type OfferCreator = components["schemas"]["OfferCreator"];
export type Slot = components["schemas"]["Slot"];
export type InternalAsset = components["schemas"]["InternalAsset"];
/** Where a Tier 2 slot stands now (#142): free, held or sold by this deal or another, or gone. */
export type OfferSlotState = Offer["slot_states"][string];
/** The edits saved on the offer (`PATCH /api/offers/{id}`), keyed by creator id. */
export type SavedEdits = Offer["edits"];

/** Tier 1: creators. Tier 2: the same creators plus Vault slots and owned events. */
export type Tier = 1 | 2;

/** One editable creator on screen: the run's values, overlaid with the saved edits, then changed. */
export interface CreatorEdit {
  included: boolean;
  cpmEur: number;
  /** A base-fee (premium) creator's fee; null for a CPM creator. These are priced by fee, not CPM. */
  feeEur: number | null;
  /**
   * Quantities by format (#131), formats at 0 left out. `{}` for a creator of an offer saved
   * before deliverables: one standard package that cannot change.
   */
  deliverables: Quantities;
}

/** Keyed by `creator_id`; holds the editable (non-blocked) Tier 1 creators only. */
export interface OfferState {
  creators: Record<number, CreatorEdit>;
  /** The deal terms on screen (#131): each set one multiplies every creator's price. */
  terms: DealTerms;
}

export type OfferAction =
  | { type: "toggle"; id: number }
  | { type: "setCpm"; id: number; cpmEur: number }
  | { type: "resetCpm"; id: number }
  | { type: "setFee"; id: number; feeEur: number }
  | { type: "resetFee"; id: number }
  /** One format's quantity, clamped 0–10; ignored when it would empty the package (#131). */
  | { type: "setQuantity"; id: number; format: string; quantity: number }
  /** The deal's terms (#131): they reprice every editable creator, Bench included. */
  | { type: "setTerms"; terms: DealTerms }
  /** A new offer came in with nothing unsaved: start from it. */
  | { type: "load"; offer: Offer }
  /**
   * A save of `sent` succeeded and returned `offer`: creators still as they were sent go back
   * to the saved state; the ones edited while the save was in flight keep their edit, unsaved.
   */
  | { type: "saved"; sent: OfferState; offer: Offer }
  /** Back to the last save. */
  | { type: "resetAll" }
  /** Back to the run's offer, edits dropped and terms back to none (saved only with Save). */
  | { type: "clearEdits" };

export interface Totals {
  tier: Tier;
  totalCents: number;
  includedCount: number;
  editableCount: number;
  /** Both null when the brief states no budget. `remainingCents` < 0 means over budget. */
  budgetCents: number | null;
  remainingCents: number | null;
  /** Projected views (#131): the included creators' median views summed. Creators only. */
  projectedViews: number;
  /** The offer CPM: the included creators' total over `projectedViews`; null without views. */
  cpmCents: number | null;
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

const BENCH_REASON_LABEL: Record<NonNullable<OfferCreator["bench_reason"]>, string> = {
  over_budget: "Over budget at the offer's run",
  weak_fit: "Weak fit for this brief",
  not_needed: "Fits, but the list was full",
};

/**
 * Why the run left a Tier 1 creator out (#131). An offer saved before bench reasons left
 * creators out only when the budget ran out, so no reason reads as over budget.
 */
export function benchReasonLabel(c: OfferCreator): string {
  return BENCH_REASON_LABEL[c.bench_reason ?? "over_budget"];
}

/** A creator priced by a fixed base fee: edited with a fee, never a CPM. */
export function isPremium(c: OfferCreator): boolean {
  return c.price_build?.mode === "premium";
}

/** The run's base fee of a premium creator; null for a CPM creator. */
function baseFee(c: OfferCreator): number | null {
  return isPremium(c) && c.price_build ? c.price_build.base_eur : null;
}

/** The run's values only, as the backend built the offer. */
export function runState(offer: Offer): OfferState {
  const creators: Record<number, CreatorEdit> = {};
  for (const c of splitCreators(offer).editable) {
    creators[c.creator_id] = {
      included: c.included,
      cpmEur: c.cpm_eur,
      feeEur: baseFee(c),
      deliverables: runPackage(c),
    };
  }
  return { creators, terms: NO_TERMS };
}

/** The offer as last saved: the run's values overlaid with `offer.edits`, and its terms. */
export function initialState(offer: Offer): OfferState {
  const creators: Record<number, CreatorEdit> = {};
  for (const c of splitCreators(offer).editable) {
    const saved = offer.edits[String(c.creator_id)];
    creators[c.creator_id] = {
      included: saved?.included ?? c.included,
      // A saved cpm_eur is only ever on a CPM creator, a saved fee_eur only on a premium one.
      cpmEur: isPremium(c) ? c.cpm_eur : (saved?.cpm_eur ?? c.cpm_eur),
      feeEur: baseFee(c) === null ? null : (saved?.fee_eur ?? baseFee(c)),
      // A saved package is only ever one that differs from the run's.
      deliverables: saved?.deliverables ? positive(saved.deliverables) : runPackage(c),
    };
  }
  return { creators, terms: savedTerms(offer) };
}

const sameEdit = (a: CreatorEdit | undefined, b: CreatorEdit | undefined) =>
  a?.included === b?.included &&
  a?.cpmEur === b?.cpmEur &&
  a?.feeEur === b?.feeEur &&
  samePackage(a?.deliverables, b?.deliverables);

/** How many creators differ from the last save, plus 1 when the terms do. */
export function unsavedCount(offer: Offer, state: OfferState): number {
  const saved = initialState(offer).creators;
  const creators = Object.keys(state.creators).filter(
    (id) => !sameEdit(state.creators[Number(id)], saved[Number(id)]),
  ).length;
  return creators + (sameTerms(state.terms, savedTerms(offer)) ? 0 : 1);
}

/**
 * The body of a save: only the creators that differ from the run, keyed by creator id. A
 * package is sent only when it differs from the run's.
 */
export function editsBody(offer: Offer, state: OfferState): SavedEdits {
  const body: SavedEdits = {};
  for (const c of splitCreators(offer).editable) {
    const edit = state.creators[c.creator_id];
    if (!edit) continue;
    const entry: SavedEdits[string] = { included: edit.included };
    const base = baseFee(c);
    if (base !== null) {
      // A base-fee creator: fee_eur only, never cpm_eur (the backend refuses it).
      if (edit.feeEur !== null && edit.feeEur !== base) entry.fee_eur = edit.feeEur;
    } else if (edit.cpmEur !== c.cpm_eur) {
      entry.cpm_eur = edit.cpmEur;
    }
    if (!samePackage(edit.deliverables, runPackage(c))) entry.deliverables = positive(edit.deliverables);
    const changed = entry.fee_eur != null || entry.cpm_eur != null || entry.deliverables != null;
    if (edit.included === c.included && !changed) continue;
    body[String(c.creator_id)] = entry;
  }
  return body;
}

/** Whether the screen differs from the run's offer (saved edits and terms included). */
export function differsFromRun(offer: Offer, state: OfferState): boolean {
  return Object.keys(editsBody(offer, state)).length > 0 || !sameTerms(state.terms, NO_TERMS);
}

function original(offer: Offer, id: number): OfferCreator | undefined {
  return splitCreators(offer).editable.find((c) => c.creator_id === id);
}

export function offerReducer(offer: Offer) {
  return (state: OfferState, action: OfferAction): OfferState => {
    if (action.type === "resetAll") return initialState(offer);
    if (action.type === "load") return initialState(action.offer);
    if (action.type === "saved") {
      const fresh = initialState(action.offer);
      const creators: Record<number, CreatorEdit> = {};
      for (const id of Object.keys(fresh.creators).map(Number)) {
        const current = state.creators[id];
        creators[id] = current && !sameEdit(current, action.sent.creators[id]) ? current : fresh.creators[id];
      }
      // Terms changed while the save was in flight stay as they are, unsaved.
      const terms = sameTerms(state.terms, action.sent.terms) ? fresh.terms : state.terms;
      return { creators, terms };
    }
    if (action.type === "clearEdits") return runState(offer);
    if (action.type === "setTerms") {
      return sameTerms(state.terms, action.terms) ? state : { ...state, terms: action.terms };
    }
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
      case "setFee":
        if (edit.feeEur === null || edit.feeEur === action.feeEur) return state;
        next = { ...edit, feeEur: action.feeEur };
        break;
      case "resetFee":
        if (edit.feeEur === null || edit.feeEur === baseFee(source)) return state;
        next = { ...edit, feeEur: baseFee(source) };
        break;
      case "resetCpm":
        if (edit.cpmEur === source.cpm_eur) return state;
        next = { ...edit, cpmEur: source.cpm_eur };
        break;
      case "setQuantity": {
        const deliverables = withQuantity(source, edit.deliverables, action.format, action.quantity);
        if (deliverables === null) return state;
        next = { ...edit, deliverables };
        break;
      }
    }
    return { ...state, creators: { ...state.creators, [action.id]: next } };
  };
}

/**
 * The creator price, one post in the main format: the backend's price at the offer CPM or fee,
 * else the same formula on the edited CPM or fee.
 */
export function unitPriceCents(offer: Offer, state: OfferState, id: number): number {
  const source = original(offer, id) ?? offer.excluded.find((c) => c.creator_id === id);
  if (!source) return 0;
  const edit = state.creators[id];
  const base = baseFee(source);
  if (base !== null && source.price_build) {
    const fee = edit?.feeEur ?? base;
    return fee === base
      ? toCents(source.price_eur)
      : offerPriceCents(fee, source.price_build.category_factor, source.price_build.partner_factor);
  }
  const cpm = edit?.cpmEur ?? source.cpm_eur;
  return cpm === source.cpm_eur
    ? toCents(source.price_eur)
    : creatorPriceCents(source.median_views_10, cpm);
}

/**
 * The creator's package before the deal terms: the creator price, then `packageTotalCents` over
 * the package. The run's package costs the creator price.
 */
export function packageCents(offer: Offer, state: OfferState, id: number): number {
  const source = original(offer, id) ?? offer.excluded.find((c) => c.creator_id === id);
  if (!source) return 0;
  const quantities = state.creators[id]?.deliverables ?? runPackage(source);
  return packageTotalCents(unitPriceCents(offer, state, id) / 100, packageLines(source, quantities));
}

/**
 * What the creator costs in the offer, like the backend's `current_price`: the package, then
 * `applyTermsCents` with the factors of the terms on screen (#131). Bench creators carry them too.
 */
export function priceCents(offer: Offer, state: OfferState, id: number): number {
  const pkg = packageCents(offer, state, id);
  return applyTermsCents(pkg / 100, termFactors(state.terms, offer.term_options));
}

/** Tier 2's Vault slots and owned events, at the prices the backend set. Never edited. */
export function tier2ExtrasCents(offer: Offer): number {
  return offerTotalCents([
    ...offer.tier2.slots.map((s) => s.value_eur),
    ...offer.tier2.internal_assets.map((a) => a.price_eur),
  ]);
}

/**
 * The edited creators' total; on Tier 2 plus its slots and events, as the backend sums them.
 * Tier 1 with no unsaved edit shows the backend's `current_total`. The projected views and the
 * offer CPM (#131) count the included creators only, on either tier: with no unsaved edit the
 * backend's `offer.reach`, else the same formulas on the screen (`effectiveCpmCents`).
 */
export function totals(offer: Offer, state: OfferState, tier: Tier = 1): Totals {
  let creatorsCents = 0;
  let includedCount = 0;
  let projectedViews = 0;
  const ids = Object.keys(state.creators).map(Number);
  for (const id of ids) {
    if (state.creators[id]?.included) {
      creatorsCents += priceCents(offer, state, id);
      includedCount += 1;
      projectedViews += creatorViews(offer, state, id);
    }
  }
  let totalCents = tier === 2 ? creatorsCents + tier2ExtrasCents(offer) : creatorsCents;
  let cpmCents = effectiveCpmCents(creatorsCents, projectedViews);
  // With nothing unsaved, Tier 1 shows the backend's saved total, and both tiers the backend's
  // reach, not the mirror's.
  if (offer.current_total != null && unsavedCount(offer, state) === 0) {
    if (tier === 1) totalCents = toCents(offer.current_total);
    if (offer.reach) {
      projectedViews = offer.reach.projected_views;
      cpmCents = offer.reach.cpm_eur == null ? null : toCents(offer.reach.cpm_eur);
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
    projectedViews,
    cpmCents,
  };
}

/**
 * A creator's projected views (#131): the median views per post × the posts in the package on
 * screen (the sum of its quantities, 1 for the standard package). 0 without views or for a
 * creator not in the offer's editable creators.
 */
export function creatorViews(offer: Offer, state: OfferState, id: number): number {
  const source = original(offer, id);
  if (!source) return 0;
  const quantities = state.creators[id]?.deliverables ?? runPackage(source);
  const posts = packagePosts(packageLines(source, quantities).map((line) => line.quantity));
  return packageViews(source.median_views_10, posts);
}

/**
 * The CPM a creator's price on screen works out to over its package's projected views (#131):
 * "€35.00 CPM at this price". Null for a creator with no views or not in the offer's editable
 * creators.
 */
export function creatorCpmCents(offer: Offer, state: OfferState, id: number): number | null {
  if (!original(offer, id)) return null;
  return effectiveCpmCents(priceCents(offer, state, id), creatorViews(offer, state, id));
}

/**
 * "High price for the reach" (#131): the creator's CPM at `reach.high_cpm_ratio` × the offer CPM
 * or more (`isHighCpm`, the mirror of `is_high_cpm`). Shown only: it never picks, prices or
 * orders a creator. False without the backend's ratio, a creator CPM or an offer CPM.
 */
export function highCpm(offer: Offer, creatorCpm: number | null, offerCpm: number | null): boolean {
  const ratio = offer.reach?.high_cpm_ratio;
  if (ratio == null || creatorCpm === null) return false;
  return isHighCpm(creatorCpm, offerCpm, ratio);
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
