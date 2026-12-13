import { describe, expect, it } from "vitest";

import { answerBody, answerHeadline, sheetDate, sheetDateTime, type ClientAnswer } from "./share";

const accepted: ClientAnswer = {
  kind: "accepted",
  name: "Maria Enache",
  note: "Please start in January.",
  tier: "tier1",
  total_eur: 9457.5,
  declined_slot_ids: [],
  at: "2026-12-12T13:20:00Z",
};

describe("the client's answer (#131)", () => {
  it("dates an answer in Romanian time", () => {
    expect(sheetDate(accepted.at)).toBe("12 Dec 2026");
    expect(sheetDateTime(accepted.at)).toMatch(/^12 Dec 2026,? 15:20$/);
  });

  it("heads an accept with the name and a change request with 'You'", () => {
    expect(answerHeadline(accepted)).toBe(`Accepted by Maria Enache · ${sheetDateTime(accepted.at)}`);
    const changes: ClientAnswer = { ...accepted, kind: "changes", tier: null, total_eur: null };
    expect(answerHeadline(changes)).toBe(`You asked for changes · ${sheetDateTime(accepted.at)}`);
  });

  it("builds the accept body with its tier, and tier1 without Tier 2 extras", () => {
    const fields = { name: "  Maria Enache ", note: " Start in January. ", tier: "tier2" as const };
    expect(answerBody("accepted", fields, true, 64500)).toEqual({
      kind: "accepted",
      name: "Maria Enache",
      note: "Start in January.",
      tier: "tier2",
      shown_total_cents: 6450000,
    });
    expect(answerBody("accepted", fields, false, 29500).tier).toBe("tier1");
  });

  it("builds the changes body with no tier, and no note when it is empty", () => {
    expect(answerBody("changes", { name: "Maria", note: "   ", tier: "tier2" }, true, 64500)).toEqual({
      kind: "changes",
      name: "Maria",
      note: null,
    });
  });
});
