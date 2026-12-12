import { describe, expect, it } from "vitest";

import { toCents } from "./pricing";
import fixture from "../../contracts/mocks/offer.json";
import {
  benchEffectCents,
  differsFromRun,
  editsBody,
  initialState,
  isFeePriced,
  offerReducer,
  priceCents,
  runState,
  splitCreators,
  tier2ExtrasCents,
  totals,
  unsavedCount,
  type Offer,
  type OfferCreator,
  type OfferState,
} from "./offer-state";

/** The fixture as saved: Ioana removed. */
const saved = fixture as Offer;
/** The same offer with no saved edits: the run's values. */
const offer: Offer = { ...saved, edits: {} };
const TUDOR = 2;
const MARA = 3;
const IOANA = 5;
const SORINA = 10; // left out at the run
const ANDA = 1; // hard-blocked, in `excluded`

function withBudget(budget: number | null): Offer {
  return { ...offer, parsed_brief: { ...offer.parsed_brief, budget_eur: budget } };
}

function run(o: Offer, ...actions: Parameters<ReturnType<typeof offerReducer>>[1][]): OfferState {
  const reduce = offerReducer(o);
  return actions.reduce(reduce, initialState(o));
}

describe("splitCreators", () => {
  it("keeps hard blocks out wherever they are listed", () => {
    const { editable, blocked } = splitCreators(offer);
    expect(editable.map((c) => c.creator_id)).toEqual([2, 3, 4, 5, 10]);
    expect(blocked.map((c) => c.creator_id)).toEqual([ANDA, 11]);

    // A hard block inside Tier 1 (not where the backend puts it) is still blocked.
    const anda = offer.excluded[0] as OfferCreator;
    const inTier1: Offer = {
      ...offer,
      tier1: { ...offer.tier1, creators: [...offer.tier1.creators, anda] },
      excluded: [anda],
    };
    const split = splitCreators(inTier1);
    expect(split.editable).toHaveLength(5);
    expect(split.blocked.map((c) => c.creator_id)).toEqual([ANDA]);
    expect(initialState(inTier1).creators[ANDA]).toBeUndefined();
  });
});

describe("totals", () => {
  it("starts at the backend total", () => {
    expect(totals(offer, initialState(offer))).toEqual({
      tier: 1,
      totalCents: 3_190_000,
      includedCount: 4,
      editableCount: 5,
      budgetCents: 4_000_000,
      remainingCents: 810_000,
    });
  });

  it("toggle off and on restores the backend total to the cent", () => {
    const off = run(offer, { type: "toggle", id: MARA });
    expect(totals(offer, off).totalCents).toBe(2_740_000);
    const on = offerReducer(offer)(off, { type: "toggle", id: MARA });
    expect(totals(offer, on).totalCents).toBe(3_190_000);
    expect(differsFromRun(offer, on)).toBe(false);
  });

  it("setCpm reprices one creator", () => {
    const edited = run(offer, { type: "setCpm", id: TUDOR, cpmEur: 12.5 });
    expect(priceCents(offer, edited, TUDOR)).toBe(1_025_000);
    expect(totals(offer, edited).totalCents).toBe(3_395_000);
    expect(differsFromRun(offer, edited)).toBe(true);

    const back = offerReducer(offer)(edited, { type: "setCpm", id: TUDOR, cpmEur: 10 });
    expect(totals(offer, back).totalCents).toBe(3_190_000);
    expect(differsFromRun(offer, back)).toBe(false);
  });

  it("over budget gives a negative remainder", () => {
    const o = withBudget(30_000);
    expect(totals(o, initialState(o)).remainingCents).toBe(-190_000);
  });

  it("no budget gives null budget and remainder", () => {
    const o = withBudget(null);
    expect(totals(o, initialState(o))).toMatchObject({
      totalCents: 3_190_000,
      budgetCents: null,
      remainingCents: null,
    });
  });
});

describe("offerReducer", () => {
  it("resetCpm and resetAll", () => {
    const edited = run(
      offer,
      { type: "setCpm", id: TUDOR, cpmEur: 15 },
      { type: "toggle", id: MARA },
    );
    const reduce = offerReducer(offer);
    expect(reduce(edited, { type: "resetCpm", id: TUDOR }).creators[TUDOR]?.cpmEur).toBe(10);
    expect(reduce(edited, { type: "resetAll" })).toEqual(initialState(offer));
  });

  it("blocked or unknown ids are ignored", () => {
    const state = initialState(offer);
    const reduce = offerReducer(offer);
    expect(reduce(state, { type: "toggle", id: ANDA })).toBe(state);
    expect(reduce(state, { type: "toggle", id: 999 })).toBe(state);
    expect(reduce(state, { type: "setCpm", id: ANDA, cpmEur: 3 })).toBe(state);
  });
});

describe("Tier 2 totals", () => {
  const none: Offer = { ...offer, tier2: { ...offer.tier2, slots: [], internal_assets: [] } };

  it("sums the Vault slots and owned events", () => {
    expect(tier2ExtrasCents(offer)).toBe(3_500_000);
    expect(tier2ExtrasCents(none)).toBe(0);
  });

  it("equals the backend's totals unedited", () => {
    const state = initialState(offer);
    expect(totals(offer, state, 1).totalCents).toBe(toCents(offer.tier1.total_eur));
    expect(totals(offer, state, 2).totalCents).toBe(toCents(offer.tier2.total_eur));
    expect(totals(offer, state).tier).toBe(1);
    expect(totals(offer, state, 2).tier).toBe(2);
  });

  it("drops by the same cents on both tiers when a creator is left out", () => {
    const before = initialState(offer);
    const after = run(offer, { type: "toggle", id: TUDOR });
    const price = priceCents(offer, before, TUDOR);
    expect(totals(offer, after, 1).totalCents).toBe(totals(offer, before, 1).totalCents - price);
    expect(totals(offer, after, 2).totalCents).toBe(totals(offer, before, 2).totalCents - price);
  });

  it("is Tier 1's total when Tier 2 adds nothing", () => {
    const state = initialState(none);
    expect(totals(none, state, 2).totalCents).toBe(totals(none, state, 1).totalCents);
  });
});

describe("saved edits", () => {
  it("start the screen at the last save", () => {
    const state = initialState(saved);
    expect(state.creators[IOANA]?.included).toBe(false);
    expect(totals(saved, state).totalCents).toBe(3_190_000 - 240_000);
    expect(runState(saved).creators[IOANA]?.included).toBe(true);
  });

  it("start at a saved CPM", () => {
    const o: Offer = { ...offer, edits: { [TUDOR]: { included: true, cpm_eur: 12.5 } } };
    const state = initialState(o);
    expect(state.creators[TUDOR]?.cpmEur).toBe(12.5);
    expect(priceCents(o, state, TUDOR)).toBe(1_025_000);
  });

  it("count the unsaved changes against the last save", () => {
    const state = initialState(saved);
    expect(unsavedCount(saved, state)).toBe(0);
    const toggled = offerReducer(saved)(state, { type: "toggle", id: MARA });
    expect(unsavedCount(saved, toggled)).toBe(1);
    const back = offerReducer(saved)(toggled, { type: "toggle", id: MARA });
    expect(unsavedCount(saved, back)).toBe(0);
  });

  it("send only the creators that differ from the run", () => {
    expect(editsBody(saved, initialState(saved))).toEqual({ [IOANA]: { included: false } });
    expect(editsBody(offer, run(offer, { type: "toggle", id: MARA }, { type: "toggle", id: MARA }))).toEqual({});
    expect(editsBody(offer, run(offer, { type: "setCpm", id: TUDOR, cpmEur: 12.5 }))).toEqual({
      [TUDOR]: { included: true, cpm_eur: 12.5 },
    });
  });

  it("clearEdits goes back to the run's offer, unsaved until Save", () => {
    const cleared = offerReducer(saved)(initialState(saved), { type: "clearEdits" });
    expect(cleared).toEqual(runState(saved));
    expect(cleared.creators[IOANA]?.included).toBe(true);
    expect(differsFromRun(saved, cleared)).toBe(false);
    expect(differsFromRun(saved, initialState(saved))).toBe(true);
    expect(unsavedCount(saved, cleared)).toBe(1);
  });

  it("resetAll goes back to the last save", () => {
    const edited = run(saved, { type: "toggle", id: TUDOR }, { type: "clearEdits" });
    expect(offerReducer(saved)(edited, { type: "resetAll" })).toEqual(initialState(saved));
  });
});

describe("fee edits", () => {
  /** Tudor as a base-fee creator: €4,000 × 1.8 (category) × 0.9 (partner) = €6,480.00. */
  function feeOffer(edits: Offer["edits"] = {}): Offer {
    const creators = offer.tier1.creators.map((c) =>
      c.creator_id === TUDOR
        ? {
            ...c,
            pricing_mode: "premium" as const,
            price_eur: 6480,
            price_build: {
              mode: "premium" as const,
              base_eur: 4000,
              category: "betting",
              category_factor: 1.8,
              factor_source: "org" as const,
              partner_factor: 0.9,
            },
          }
        : c,
    );
    return { ...offer, tier1: { ...offer.tier1, creators }, edits };
  }

  it("a base-fee creator is fee-priced and starts at the run's fee", () => {
    const o = feeOffer();
    const tudor = splitCreators(o).editable.find((c) => c.creator_id === TUDOR) as OfferCreator;
    expect(isFeePriced(tudor)).toBe(true);
    expect(initialState(o).creators[TUDOR]?.feeEur).toBe(4000);
    expect(initialState(o).creators[MARA]?.feeEur).toBeNull();
    expect(priceCents(o, initialState(o), TUDOR)).toBe(648_000);
  });

  it("reprices as fee × the run's multipliers and saves fee_eur", () => {
    const o = feeOffer();
    const edited = run(o, { type: "setFee", id: TUDOR, feeEur: 5000 });
    expect(priceCents(o, edited, TUDOR)).toBe(810_000);
    expect(editsBody(o, edited)).toEqual({ [TUDOR]: { included: true, fee_eur: 5000 } });
    expect(unsavedCount(o, edited)).toBe(1);

    const reset = offerReducer(o)(edited, { type: "resetFee", id: TUDOR });
    expect(reset.creators[TUDOR]?.feeEur).toBe(4000);
    expect(editsBody(o, reset)).toEqual({});
  });

  it("a CPM creator ignores setFee", () => {
    const o = feeOffer();
    const state = initialState(o);
    expect(offerReducer(o)(state, { type: "setFee", id: MARA, feeEur: 5000 })).toBe(state);
  });

  it("an offer saved before price build-ups stays on CPM even when premium", () => {
    const creator = { ...(offer.tier1.creators[0] as OfferCreator), pricing_mode: "premium" as const };
    delete creator.price_build;
    expect(isFeePriced(creator)).toBe(false);
  });

  it("starts at a saved fee, at the same price the backend saved", () => {
    const o = feeOffer({ [TUDOR]: { included: true, fee_eur: 5000 } });
    const state = initialState(o);
    expect(state.creators[TUDOR]?.feeEur).toBe(5000);
    expect(priceCents(o, state, TUDOR)).toBe(810_000);
    expect(unsavedCount(o, state)).toBe(0);
    expect(editsBody(o, state)).toEqual({ [TUDOR]: { included: true, fee_eur: 5000 } });
  });
});

describe("benchEffectCents", () => {
  it("is what is left of the budget once the creator is added", () => {
    expect(benchEffectCents(saved, initialState(saved), IOANA)).toBe(4_000_000 - (2_950_000 + 240_000));
  });

  it("is negative when adding goes over the budget", () => {
    expect(benchEffectCents(offer, initialState(offer), SORINA)).toBe(-690_000);
  });

  it("is null when the brief states no budget", () => {
    const o = withBudget(null);
    expect(benchEffectCents(o, initialState(o), SORINA)).toBeNull();
  });
});
