import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import fixture from "../../../contracts/mocks/offer.json";
import type { Offer } from "@/lib/offer-state";
import { BriefSummary } from "./BriefSummary";

const OFFER = fixture as Offer;

function stageValue(): string | null {
  const term = screen.getByText("Stage", { selector: "dt" });
  return term.nextElementSibling?.textContent ?? null;
}

describe("BriefSummary", () => {
  it("shows the brief's stage", () => {
    render(<BriefSummary offer={OFFER} />);
    expect(stageValue()).toBe("Awareness");
  });

  it("reads Not set for a brief with no stage, or one saved before stages", () => {
    const none = { ...OFFER, parsed_brief: { ...OFFER.parsed_brief, objective_stage: null } };
    const { unmount } = render(<BriefSummary offer={none} />);
    expect(stageValue()).toBe("Not set");
    unmount();
    const before = { ...OFFER.parsed_brief };
    delete before.objective_stage;
    render(<BriefSummary offer={{ ...OFFER, parsed_brief: before }} />);
    expect(stageValue()).toBe("Not set");
  });
});
