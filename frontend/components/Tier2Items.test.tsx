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
    render(<Tier2SlotCard slot={slot} brand="Pepsi" />);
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

  it("shows only the offer brand's preview", () => {
    const base = slot.previews[0]!;
    const pepsi = { ...base, brand: "Pepsi", variant: "hero" as const };
    const coke = { ...base, brand: "Coca-Cola", variant: "hero" as const, image_url: "https://x.test/coke.png" };
    const { rerender } = render(<Tier2SlotCard slot={{ ...slot, previews: [pepsi, coke] }} brand="Coca Cola" />);
    expect(screen.getByRole("img", { name: "Coca-Cola hero preview" })).toHaveAttribute("src", "https://x.test/coke.png");
    expect(screen.queryByRole("img", { name: /Pepsi/ })).toBeNull();
    rerender(<Tier2SlotCard slot={{ ...slot, previews: [pepsi] }} brand="Coca-Cola" />);
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText("No preview yet")).toBeInTheDocument();
  });

  it("shows a placeholder without a preview", () => {
    render(<Tier2SlotCard slot={{ ...slot, previews: [] }} brand="Pepsi" />);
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
    expect(document.querySelector('[data-icon="event"]')).not.toBeNull();
  });

  it("shows a catalog track with a music icon and its price", () => {
    const track = { ...asset, id: "asset-3", kind: "music_sync" as const, name: "Slabiciuni", price_eur: 8000 };
    render(<InternalAssetCard asset={track} />);
    expect(screen.getByRole("article", { name: "Slabiciuni" })).toBeInTheDocument();
    expect(document.querySelector('[data-icon="music"]')).not.toBeNull();
    expect(document.querySelector('[data-icon="event"]')).toBeNull();
    expect(screen.getByText("€8,000.00")).toBeInTheDocument();
  });
});
