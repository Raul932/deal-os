import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/offer.json";
import {
  assetRole,
  creatorRole,
  servesStage,
  servingCount,
  servingLine,
  slotRole,
  stageLabel,
  STAGE_LABEL,
} from "./funnel";
import { initialState, offerReducer, type Offer } from "./offer-state";

/** As saved: Tudor (YouTube), Mara (TikTok) and Vlad (YouTube) in; Ioana and Sorina on the Bench. */
const OFFER = fixture as Offer;

describe("roles", () => {
  it("reads each line's role from the offer", () => {
    expect(creatorRole(OFFER, 2)).toBe("consideration");
    expect(creatorRole(OFFER, 3)).toBe("awareness");
    expect(slotRole(OFFER, 7)).toBe("consideration");
    expect(assetRole(OFFER, "owned-event-beach-festival")).toBe("awareness");
  });
  it("is null for a line with no role, or an offer read before roles", () => {
    expect(creatorRole(OFFER, 1)).toBeNull(); // excluded, no platform
    const before = { ...OFFER, roles: undefined } as unknown as Offer;
    expect(creatorRole(before, 2)).toBeNull();
    expect(slotRole(before, 7)).toBeNull();
  });
});

describe("stage labels", () => {
  it("names each stage, and Not set", () => {
    expect(STAGE_LABEL).toEqual({
      awareness: "Awareness",
      consideration: "Consideration",
      conversion: "Conversion",
    });
    expect(stageLabel("conversion")).toBe("Conversion");
    expect(stageLabel(null)).toBe("Not set");
    expect(stageLabel(undefined)).toBe("Not set");
  });
  it("a line serves only the stage it has", () => {
    expect(servesStage("awareness", "awareness")).toBe(true);
    expect(servesStage("consideration", "awareness")).toBe(false);
    expect(servesStage(null, "awareness")).toBe(false);
    expect(servesStage("awareness", null)).toBe(false);
  });
});

describe("servingCount", () => {
  const state = initialState(OFFER);

  it("counts the included creators on Tier 1: 1 of 3 lines serve awareness", () => {
    const count = servingCount(OFFER, state, 1);
    expect(count).toEqual({ serving: 1, lines: 3 });
    expect(servingLine(count!, "awareness")).toBe("1 of 3 lines serve awareness");
  });

  it("adds the Vault slots and owned events on Tier 2", () => {
    expect(servingCount(OFFER, state, 2)).toEqual({ serving: 2, lines: 5 });
  });

  it("follows the creators switched on and off", () => {
    const reduce = offerReducer(OFFER);
    const withIoana = reduce(state, { type: "toggle", id: 5 }); // Instagram: awareness
    expect(servingCount(OFFER, withIoana, 1)).toEqual({ serving: 2, lines: 4 });
    const withoutMara = reduce(withIoana, { type: "toggle", id: 3 });
    expect(servingCount(OFFER, withoutMara, 1)).toEqual({ serving: 1, lines: 3 });
  });

  it("counts against the brief's stage", () => {
    const consideration = {
      ...OFFER,
      parsed_brief: { ...OFFER.parsed_brief, objective_stage: "consideration" as const },
    };
    expect(servingCount(consideration, state, 1)).toEqual({ serving: 2, lines: 3 });
  });

  it("is null when the brief has no stage", () => {
    const none = { ...OFFER, parsed_brief: { ...OFFER.parsed_brief, objective_stage: null } };
    expect(servingCount(none, state, 1)).toBeNull();
    expect(servingCount(none, state, 2)).toBeNull();
  });

  it("says one line in the singular", () => {
    expect(servingLine({ serving: 0, lines: 1 }, "conversion")).toBe("0 of 1 line serves conversion");
  });
});
