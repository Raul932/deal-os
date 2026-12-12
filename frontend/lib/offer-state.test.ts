import { describe, expect, it } from "vitest";

import { NO_TERMS } from "./deal-terms";
import { toCents } from "./pricing";
import fixture from "../../contracts/mocks/offer.json";
import {
  benchEffectCents,
  benchReasonLabel,
  creatorCpmCents,
  differsFromRun,
  editsBody,
  highCpm,
  initialState,
  offerReducer,
  packageCents,
  priceCents,
  runState,
  splitCreators,
  tier2ExtrasCents,
  totals,
  unitPriceCents,
  unsavedCount,
  type Offer,
  type OfferCreator,
  type OfferState,
  creatorViews,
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

function reduce(state: OfferState, action: Parameters<ReturnType<typeof offerReducer>>[1]): OfferState {
  return offerReducer(offer)(state, action);
}

function run(o: Offer, ...actions: Parameters<ReturnType<typeof offerReducer>>[1][]): OfferState {
  const reduce = offerReducer(o);
  return actions.reduce(reduce, initialState(o));
}

describe("benchReasonLabel", () => {
  const sorina = offer.tier1.creators.find((c) => c.creator_id === SORINA) as OfferCreator;
  it("names each reason the run gives", () => {
    expect(benchReasonLabel({ ...sorina, bench_reason: "over_budget" })).toBe("Over budget at the offer's run");
    expect(benchReasonLabel({ ...sorina, bench_reason: "weak_fit" })).toBe("Weak fit for this brief");
    expect(benchReasonLabel({ ...sorina, bench_reason: "not_needed" })).toBe("Fits, but the list was full");
  });
  it("reads an offer saved before bench reasons as over budget", () => {
    expect(benchReasonLabel({ ...sorina, bench_reason: null })).toBe("Over budget at the offer's run");
    const old: OfferCreator = { ...sorina };
    delete old.bench_reason;
    expect(benchReasonLabel(old)).toBe("Over budget at the offer's run");
  });
});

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
      // Tudor 820K + Mara 450K + Vlad 1.2M + Ioana 300K at €31,900.00
      projectedViews: 2_770_000,
      cpmCents: 1152, // 11.516…
    });
  });

  it("shows the backend's saved total when nothing is unsaved, the mirror's once edited", () => {
    const saved = { ...offer, current_total: 31_900.01 };
    expect(totals(saved, initialState(saved)).totalCents).toBe(3_190_001);
    const edited = run(saved, { type: "toggle", id: MARA });
    expect(totals(saved, edited).totalCents).toBe(2_740_000);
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

describe("reach (#131)", () => {
  it("switching a creator off lowers the projected views by its median views, and the CPM follows", () => {
    const before = totals(offer, initialState(offer));
    const off = totals(offer, run(offer, { type: "toggle", id: MARA }));
    expect(before.projectedViews - off.projectedViews).toBe(450_000); // Mara's median views
    expect(off.projectedViews).toBe(2_320_000);
    expect(off.cpmCents).toBe(1181); // €27,400.00 over 2,320,000 = 11.810…
  });

  it("a repriced creator moves the CPM, not the views", () => {
    const edited = totals(offer, run(offer, { type: "setCpm", id: TUDOR, cpmEur: 12.5 }));
    expect(edited.projectedViews).toBe(2_770_000);
    expect(edited.cpmCents).toBe(1226); // €33,950.00 over 2,770,000 = 12.256…
  });

  it("no included creator gives 0 views and no CPM", () => {
    const none = run(
      offer,
      { type: "toggle", id: TUDOR },
      { type: "toggle", id: MARA },
      { type: "toggle", id: 4 },
      { type: "toggle", id: IOANA },
    );
    expect(totals(offer, none)).toMatchObject({ projectedViews: 0, cpmCents: null });
  });

  it("shows the backend's reach with nothing unsaved", () => {
    const read: Offer = { ...saved, current_total: 29_500 };
    expect(read.reach).toEqual({ projected_views: 2_470_000, cpm_eur: 11.94, high_cpm_ratio: 3 });
    expect(totals(read, initialState(read))).toMatchObject({ projectedViews: 2_470_000, cpmCents: 1194 });
    // The mirror gives the same figures for the saved state.
    const mirror = totals(saved, initialState(saved));
    expect(mirror).toMatchObject({ projectedViews: 2_470_000, cpmCents: 1194 });
  });

  it("Tier 2 changes neither figure", () => {
    const state = initialState(offer);
    const one = totals(offer, state, 1);
    const two = totals(offer, state, 2);
    expect(two.totalCents).toBeGreaterThan(one.totalCents);
    expect([two.projectedViews, two.cpmCents]).toEqual([one.projectedViews, one.cpmCents]);
  });

  it("gives a creator's CPM at its price on screen", () => {
    expect(creatorCpmCents(offer, initialState(offer), TUDOR)).toBe(1000); // €8,200 over 820,000
    const edited = run(offer, { type: "setCpm", id: TUDOR, cpmEur: 35 });
    expect(creatorCpmCents(offer, edited, TUDOR)).toBe(3500);
    expect(creatorCpmCents(offer, edited, ANDA)).toBeNull(); // blocked: not on screen as editable
  });

  it("a 3-post package projects 3 times the views, so its CPM does not move (Majii case)", () => {
    const state = run(offer, { type: "setQuantity", id: TUDOR, format: "youtube_integration", quantity: 3 });
    const before = initialState(offer);
    expect(creatorViews(offer, state, TUDOR)).toBe(3 * creatorViews(offer, before, TUDOR));
    expect(creatorCpmCents(offer, state, TUDOR)).toBe(creatorCpmCents(offer, before, TUDOR));
    expect(totals(offer, state).projectedViews - totals(offer, before).projectedViews).toBe(2 * 820_000);
    const cpm = creatorCpmCents(offer, state, TUDOR);
    expect(highCpm(offer, cpm, totals(offer, state).cpmCents)).toBe(false);
  });

  it("flags a creator at three times the offer CPM or more", () => {
    expect(highCpm(offer, 3456, 1152)).toBe(true);
    expect(highCpm(offer, 3455, 1152)).toBe(false);
    expect(highCpm(offer, 5000, null)).toBe(false);
    expect(highCpm(offer, null, 1152)).toBe(false);
    expect(highCpm({ ...offer, reach: null }, 5000, 1000)).toBe(false);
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

describe("base-fee (premium) creators", () => {
  it("start at the run's base fee; a CPM creator has no fee", () => {
    const state = initialState(offer);
    expect(state.creators[SORINA]?.feeEur).toBe(10_000);
    expect(state.creators[TUDOR]?.feeEur).toBeNull();
  });

  it("a fee edit reprices through the offer_price mirror and is sent as fee_eur, never cpm_eur", () => {
    const edited = run(offer, { type: "setFee", id: SORINA, feeEur: 5000 }, { type: "toggle", id: SORINA });
    expect(priceCents(offer, edited, SORINA)).toBe(750_000); // 5000 × 1.5
    expect(editsBody(offer, edited)).toEqual({ [SORINA]: { included: true, fee_eur: 5000 } });
    expect(run(offer, { type: "setCpm", id: SORINA, cpmEur: 3 }).creators[SORINA]?.cpmEur).toBe(3);
    expect(editsBody(offer, run(offer, { type: "setCpm", id: SORINA, cpmEur: 3 }))).toEqual({});
    expect(reduce(edited, { type: "resetFee", id: SORINA }).creators[SORINA]?.feeEur).toBe(10_000);
  });

  it("a saved fee_eur is loaded, priced, and kept in the next save", () => {
    const o: Offer = { ...offer, edits: { [SORINA]: { included: true, fee_eur: 5000 } } };
    const state = initialState(o);
    expect(state.creators[SORINA]?.feeEur).toBe(5000);
    expect(priceCents(o, state, SORINA)).toBe(750_000);
    expect(unsavedCount(o, state)).toBe(0);
    const next = offerReducer(o)(state, { type: "toggle", id: MARA });
    expect(editsBody(o, next)).toEqual({
      [SORINA]: { included: true, fee_eur: 5000 },
      [MARA]: { included: false },
    });
    expect(totals(o, state).totalCents).toBe(3_190_000 + 750_000);
  });

  it("an unchanged fee sends no fee_eur", () => {
    expect(editsBody(offer, run(offer, { type: "toggle", id: SORINA }))).toEqual({ [SORINA]: { included: true } });
  });
});

describe("the saved action", () => {
  it("resets what was sent and keeps what changed while the save was in flight", () => {
    const sent = run(offer, { type: "toggle", id: MARA });
    const during = offerReducer(offer)(sent, { type: "toggle", id: TUDOR });
    const savedOffer: Offer = { ...offer, edits: { [MARA]: { included: false } } };
    const after = offerReducer(offer)(during, { type: "saved", sent, offer: savedOffer });
    expect(after.creators[MARA]?.included).toBe(false);
    expect(after.creators[TUDOR]?.included).toBe(false);
    expect(unsavedCount(savedOffer, after)).toBe(1);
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

describe("deliverables (#131)", () => {
  /** Tudor at €3,500.00 (350K views × €10), the YouTube formats and the default package. */
  const at3500: Offer = {
    ...offer,
    tier1: {
      ...offer.tier1,
      creators: offer.tier1.creators.map((c) =>
        c.creator_id === TUDOR
          ? {
              ...c,
              median_views_10: 350_000,
              price_eur: 3500,
              deliverables: c.deliverables.map((d) => ({ ...d, unit_eur: 3500, total_eur: 3500 })),
            }
          : c,
      ),
    },
  };
  const addShort = { type: "setQuantity", id: TUDOR, format: "youtube_short", quantity: 1 } as const;

  it("starts at the run's package", () => {
    expect(initialState(offer).creators[TUDOR]?.deliverables).toEqual({ youtube_integration: 1 });
    expect(initialState(offer).creators[MARA]?.deliverables).toEqual({ tiktok_video: 1 });
  });

  it("one more Short adds a quarter of the price: €3,500.00 → €4,375.00", () => {
    const state = run(at3500, addShort);
    expect(state.creators[TUDOR]?.deliverables).toEqual({ youtube_integration: 1, youtube_short: 1 });
    expect(unitPriceCents(at3500, state, TUDOR)).toBe(350_000);
    expect(priceCents(at3500, state, TUDOR)).toBe(437_500);
    expect(priceCents(at3500, initialState(at3500), TUDOR)).toBe(350_000);
  });

  it("reprices the total without a request, and counts as unsaved", () => {
    const state = run(offer, addShort);
    expect(priceCents(offer, state, TUDOR)).toBe(820_000 + 205_000);
    expect(totals(offer, state).totalCents).toBe(3_190_000 + 205_000);
    expect(unsavedCount(offer, state)).toBe(1);
    expect(differsFromRun(offer, state)).toBe(true);
  });

  it("a deliverable rides on an edited CPM", () => {
    const state = run(at3500, { type: "setCpm", id: TUDOR, cpmEur: 12 }, addShort);
    expect(unitPriceCents(at3500, state, TUDOR)).toBe(420_000);
    expect(priceCents(at3500, state, TUDOR)).toBe(525_000);
  });

  it("clamps to 10 and never empties the package", () => {
    const many = run(at3500, { type: "setQuantity", id: TUDOR, format: "youtube_short", quantity: 25 });
    expect(many.creators[TUDOR]?.deliverables.youtube_short).toBe(10);
    const state = initialState(at3500);
    const reduce = offerReducer(at3500);
    expect(reduce(state, { type: "setQuantity", id: TUDOR, format: "youtube_integration", quantity: 0 })).toBe(state);
    expect(reduce(state, { type: "setQuantity", id: TUDOR, format: "instagram_reel", quantity: 1 })).toBe(state);
    const swapped = run(
      at3500,
      { type: "setQuantity", id: TUDOR, format: "youtube_dedicated", quantity: 1 },
      { type: "setQuantity", id: TUDOR, format: "youtube_integration", quantity: 0 },
    );
    expect(swapped.creators[TUDOR]?.deliverables).toEqual({ youtube_dedicated: 1 });
    expect(priceCents(at3500, swapped, TUDOR)).toBe(700_000); // a dedicated video at 2.0
  });

  it("editsBody omits the default package and sends a changed one", () => {
    expect(editsBody(offer, run(offer, addShort))).toEqual({
      [TUDOR]: { included: true, deliverables: { youtube_integration: 1, youtube_short: 1 } },
    });
    const back = run(offer, addShort, { type: "setQuantity", id: TUDOR, format: "youtube_short", quantity: 0 });
    expect(editsBody(offer, back)).toEqual({});
    expect(differsFromRun(offer, back)).toBe(false);
  });

  it("a saved package loads, is priced, and is not unsaved", () => {
    const o: Offer = {
      ...at3500,
      edits: { [TUDOR]: { included: true, deliverables: { youtube_integration: 1, youtube_short: 1 } } },
    };
    const state = initialState(o);
    expect(state.creators[TUDOR]?.deliverables).toEqual({ youtube_integration: 1, youtube_short: 1 });
    expect(priceCents(o, state, TUDOR)).toBe(437_500);
    expect(unsavedCount(o, state)).toBe(0);
    expect(editsBody(o, state)).toEqual(o.edits);
  });

  it("an offer saved before deliverables keeps its price and cannot change its package", () => {
    const old: Offer = {
      ...offer,
      tier1: {
        ...offer.tier1,
        creators: offer.tier1.creators.map((c) => ({ ...c, formats: [], deliverables: [] })),
      },
    };
    const state = initialState(old);
    expect(state.creators[TUDOR]?.deliverables).toEqual({});
    expect(priceCents(old, state, TUDOR)).toBe(820_000);
    expect(offerReducer(old)(state, addShort)).toBe(state);
    expect(totals(old, state).totalCents).toBe(3_190_000);
    expect(editsBody(old, state)).toEqual({});
  });
});

describe("deal terms (#131)", () => {
  const threeMonths = { type: "setTerms", terms: { ...NO_TERMS, exclusivity: "3_months" } } as const;
  const allThree = {
    type: "setTerms",
    terms: { exclusivity: "3_months", usage_rights: true, peak_season: true },
  } as const;
  /** Tudor at €3,500.00 with the default package. */
  const at3500: Offer = {
    ...offer,
    tier1: {
      ...offer.tier1,
      creators: offer.tier1.creators.map((c) =>
        c.creator_id === TUDOR ? { ...c, median_views_10: 350_000, price_eur: 3500 } : c,
      ),
    },
  };

  it("starts from the saved terms, none on the fixture", () => {
    expect(initialState(offer).terms).toEqual(NO_TERMS);
    const old: Offer = { ...offer };
    delete (old as Partial<Offer>).terms;
    expect(initialState(old).terms).toEqual(NO_TERMS);
  });

  it("€3,500.00 with 3 months of exclusivity is €4,550.00; with all three €7,098.00", () => {
    expect(priceCents(at3500, run(at3500, threeMonths), TUDOR)).toBe(455_000);
    expect(priceCents(at3500, run(at3500, allThree), TUDOR)).toBe(709_800);
    expect(packageCents(at3500, run(at3500, allThree), TUDOR)).toBe(350_000);
  });

  it("multiplies the package, not only the creator price", () => {
    const state = run(at3500, { type: "setQuantity", id: TUDOR, format: "youtube_short", quantity: 1 }, threeMonths);
    expect(packageCents(at3500, state, TUDOR)).toBe(437_500);
    expect(priceCents(at3500, state, TUDOR)).toBe(568_750); // 4375 × 1.3
  });

  it("reprices every included creator and the total without a request", () => {
    const state = run(offer, threeMonths);
    expect(priceCents(offer, state, MARA)).toBe(585_000);
    expect(totals(offer, state).totalCents).toBe(4_147_000); // (8200 + 4500 + 16800 + 2400) × 1.3
  });

  it("a Bench price carries the terms", () => {
    const state = run(offer, threeMonths);
    expect(priceCents(offer, state, SORINA)).toBe(1_950_000);
    expect(benchEffectCents(offer, state, SORINA)).toBe(4_000_000 - (4_147_000 + 1_950_000));
  });

  it("a Tier 2 total adds the slots and events unchanged", () => {
    const state = run(offer, threeMonths);
    expect(tier2ExtrasCents(offer)).toBe(3_500_000);
    expect(totals(offer, state, 2).totalCents).toBe(4_147_000 + 3_500_000);
  });

  it("setting a term counts as one unsaved change; setting it back as none", () => {
    const state = run(offer, allThree);
    expect(unsavedCount(offer, state)).toBe(1);
    expect(differsFromRun(offer, state)).toBe(true);
    expect(editsBody(offer, state)).toEqual({});
    const back = run(offer, allThree, { type: "setTerms", terms: NO_TERMS });
    expect(unsavedCount(offer, back)).toBe(0);
    expect(differsFromRun(offer, back)).toBe(false);
  });

  it("saved terms load priced, are not unsaved, and resetAll and clearEdits handle them", () => {
    const o: Offer = { ...at3500, terms: { ...NO_TERMS, exclusivity: "3_months" } };
    const state = initialState(o);
    expect(priceCents(o, state, TUDOR)).toBe(455_000);
    expect(unsavedCount(o, state)).toBe(0);
    const reduce = offerReducer(o);
    const changed = reduce(state, allThree);
    expect(reduce(changed, { type: "resetAll" }).terms).toEqual(o.terms);
    const cleared = reduce(state, { type: "clearEdits" });
    expect(cleared.terms).toEqual(NO_TERMS);
    expect(unsavedCount(o, cleared)).toBe(1);
  });

  it("the saved action keeps terms changed while the save was in flight", () => {
    const sent = run(offer, threeMonths);
    const savedOffer: Offer = { ...offer, terms: sent.terms };
    const after = offerReducer(offer)(sent, { type: "saved", sent, offer: savedOffer });
    expect(after.terms).toEqual(sent.terms);
    expect(unsavedCount(savedOffer, after)).toBe(0);
    const during = offerReducer(offer)(sent, allThree);
    const kept = offerReducer(offer)(during, { type: "saved", sent, offer: savedOffer });
    expect(kept.terms).toEqual(allThree.terms);
    expect(unsavedCount(savedOffer, kept)).toBe(1);
  });

  it("no options prices no terms", () => {
    const o: Offer = { ...offer, term_options: null };
    expect(priceCents(o, run(o, threeMonths), TUDOR)).toBe(820_000);
  });
});
