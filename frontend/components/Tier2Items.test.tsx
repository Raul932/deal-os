import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/offer.json";
import type { Offer } from "@/lib/offer-state";
import { InternalAssetCard } from "./InternalAssetCard";
import { Tier2SlotCard } from "./Tier2SlotCard";

const offer = fixture as Offer;
const slot = offer.tier2.slots[0]!;
const asset = offer.tier2.internal_assets[0]!;

describe("Tier2SlotCard", () => {
  it("shows the production, scene, level, price and preview", () => {
    render(<Tier2SlotCard slot={slot} />);
    expect(screen.getByText("Weekend la mare")).toBeInTheDocument();
    expect(screen.getByText("film")).toBeInTheDocument();
    expect(screen.getByText("Scene 6 · EXT. PLAJĂ — NOAPTE")).toBeInTheDocument();
    expect(screen.getByText("prop")).toBeInTheDocument();
    expect(screen.getByText("€15,000.00")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Pepsi hero preview" })).toHaveAttribute(
      "src",
      "https://placehold.co/1024x576?text=Pepsi+hero+preview",
    );
    expect(screen.getByText("Concept preview")).toBeInTheDocument();
  });

  it("shows a placeholder without a preview", () => {
    render(<Tier2SlotCard slot={{ ...slot, previews: [] }} />);
    expect(screen.getByText("No preview yet")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });
});

describe("InternalAssetCard", () => {
  it("shows the event's name, description and price", () => {
    render(<InternalAssetCard asset={asset} />);
    expect(screen.getByText("Beach festival stage branding (mock)")).toBeInTheDocument();
    expect(screen.getByText(asset.description)).toBeInTheDocument();
    expect(screen.getByText("€20,000.00")).toBeInTheDocument();
  });
});
