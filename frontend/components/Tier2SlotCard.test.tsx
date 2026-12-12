import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import type { Offer, OfferSlotState } from "@/lib/offer-state";
import { Tier2SlotCard } from "./Tier2SlotCard";

const offer = fixture as Offer;
const slot = offer.tier2.slots[0]!;

const BADGES = ["Sold to another deal", "Also held by another deal", "Not held by this deal", "No longer in the Vault"];

function badges(state?: OfferSlotState): string[] {
  const { unmount } = render(<Tier2SlotCard slot={slot} brand={offer.brand} state={state} />);
  const shown = BADGES.filter((text) => screen.queryByText(text) !== null);
  unmount();
  return shown;
}

describe("Tier2SlotCard slot state (#142)", () => {
  it("says when another deal bought or holds the slot, or it left the Vault", () => {
    expect(badges("sold_elsewhere")).toEqual(["Sold to another deal"]);
    expect(badges("held_elsewhere")).toEqual(["Also held by another deal"]);
    expect(badges("gone")).toEqual(["No longer in the Vault"]);
    expect(badges("not_held")).toEqual(["Not held by this deal"]);
  });

  it("shows no badge on a slot this deal holds or bought, a free one, or with no state", () => {
    for (const state of ["held_here", "sold_here", "available", undefined] as const) {
      expect(badges(state)).toEqual([]);
    }
  });
});

describe("Tier2SlotCard funnel role (#131)", () => {
  it("shows the slot's role, marked when it serves the brief", () => {
    const { unmount } = render(<Tier2SlotCard slot={slot} brand={offer.brand} role="consideration" />);
    expect(screen.getByText("Consideration")).toHaveAttribute("data-serves", "false");
    unmount();
    render(<Tier2SlotCard slot={slot} brand={offer.brand} role="consideration" serves />);
    expect(screen.getByText("Consideration · serves the brief")).toHaveAttribute("data-serves", "true");
  });

  it("shows no chip without a role", () => {
    render(<Tier2SlotCard slot={slot} brand={offer.brand} />);
    expect(document.querySelector("[data-role]")).toBeNull();
  });
});
