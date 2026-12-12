import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/offer.json";
import {
  initialState,
  isEdited,
  offerReducer,
  priceCents,
  splitCreators,
  totals,
  type Offer,
  type OfferCreator,
  type OfferState,
} from "./offer-state";

const offer = fixture as Offer;
const TUDOR = 2;
const MARA = 3;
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
    expect(isEdited(offer, on)).toBe(false);
  });

  it("setCpm reprices one creator", () => {
    const edited = run(offer, { type: "setCpm", id: TUDOR, cpmEur: 12.5 });
    expect(priceCents(offer, edited, TUDOR)).toBe(1_025_000);
    expect(totals(offer, edited).totalCents).toBe(3_395_000);
    expect(isEdited(offer, edited)).toBe(true);

    const back = offerReducer(offer)(edited, { type: "setCpm", id: TUDOR, cpmEur: 10 });
    expect(totals(offer, back).totalCents).toBe(3_190_000);
    expect(isEdited(offer, back)).toBe(false);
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
