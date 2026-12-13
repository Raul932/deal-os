import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import fixture from "../../../contracts/mocks/offer.json";
import type { Offer, OfferCreator } from "@/lib/offer-state";
import { BenchRow } from "./BenchRow";

const offer = fixture as Offer;
const SORINA = offer.tier1.creators.find((c) => c.creator_id === 10) as OfferCreator;

function renderRow(over: { cpmCents?: number | null; highCpm?: boolean } = {}) {
  render(
    <ul>
      <BenchRow creator={SORINA} priceCents={1_500_000} effectCents={null} onAdd={vi.fn()} {...over} />
    </ul>,
  );
}

describe("BenchRow reach (#131)", () => {
  it("shows the CPM the price works out to", () => {
    renderRow({ cpmCents: 15000 });
    expect(screen.getByText(/· €150\.00 CPM at this price/)).toBeInTheDocument();
    expect(screen.queryByText("High price for the reach")).toBeNull();
  });

  it("says High price for the reach only when flagged", () => {
    renderRow({ cpmCents: 15000, highCpm: true });
    expect(screen.getByText("High price for the reach")).toBeInTheDocument();
  });

  it("shows no CPM without views", () => {
    renderRow({ cpmCents: null, highCpm: true });
    expect(screen.queryByText(/CPM at this price/)).toBeNull();
    expect(screen.queryByText("High price for the reach")).toBeNull();
  });
});

describe("BenchRow on a Won deal (#131)", () => {
  it("disables Add", () => {
    const onAdd = vi.fn();
    render(
      <ul>
        <BenchRow creator={SORINA} priceCents={1_500_000} effectCents={null} onAdd={onAdd} disabled />
      </ul>,
    );
    expect(screen.getByRole("button", { name: `Add ${SORINA.name} to the offer` })).toBeDisabled();
  });
});
