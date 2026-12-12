import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import type { Offer } from "@/lib/offer-state";
import { OfferEditor } from "./OfferEditor";

const offer = fixture as Offer;
const total = () => within(screen.getByRole("complementary", { name: "Offer totals" }));

afterEach(() => vi.restoreAllMocks());

describe("OfferEditor", () => {
  it("a radar offer shows the Radar tag", () => {
    render(<OfferEditor offer={{ ...offer, source: "radar" }} />);
    const header = screen.getByRole("heading", { level: 1 }).closest("header")!;
    expect(within(header).getByText("Radar")).toBeInTheDocument();
  });

  it("a brief offer has no Radar tag", () => {
    render(<OfferEditor offer={offer} />);
    expect(screen.queryByText("Radar")).toBeNull();
  });

  it("renders the header, Tier 1 cards and the blocked section", () => {
    render(<OfferEditor offer={offer} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pepsi");
    expect(screen.getByText(/Competitors: Coca-Cola/)).toBeInTheDocument();
    expect(screen.getByText(/cooldown 60 days/)).toBeInTheDocument();
    expect(screen.getAllByRole("switch")).toHaveLength(5);
    const blocked = screen.getByRole("region", { name: /Blocked and excluded/ });
    expect(within(blocked).getByText("Anda Ionescu (mock)")).toBeInTheDocument();
    expect(within(blocked).queryByRole("switch")).toBeNull();
  });

  it("toggle and slider change the total without a request", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<OfferEditor offer={offer} />);
    expect(total().getByText("€31,900.00")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("switch", { name: "Include Mara Stan (mock) in offer" }));
    expect(total().getByText("€27,400.00")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("slider", { name: "CPM for Tudor Pavel (mock)" }), {
      target: { value: "12.5" },
    });
    expect(total().getByText("€29,450.00")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("toggle off and on returns to the backend total", async () => {
    render(<OfferEditor offer={offer} />);
    const mara = screen.getByRole("switch", { name: "Include Mara Stan (mock) in offer" });
    await userEvent.click(mara);
    await userEvent.click(mara);
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
    expect(screen.queryByText("Edited · not saved")).toBeNull();
  });

  it("an offer with nothing editable shows an empty state", () => {
    const allBlocked: Offer = {
      ...offer,
      tier1: {
        ...offer.tier1,
        creators: offer.tier1.creators.map((c) => ({ ...c, severity: "hard_block" as const })),
        total_eur: 0,
      },
    };
    render(<OfferEditor offer={allBlocked} />);
    expect(screen.getByText("No creators fit this brief")).toBeInTheDocument();
    expect(total().getByText("€0.00")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it("starts on Tier 1 without the Tier 2 sections", () => {
    render(<OfferEditor offer={offer} />);
    expect(screen.getByRole("radio", { name: "Tier 1" })).toBeChecked();
    expect(screen.queryByRole("heading", { name: /Vault slots/ })).toBeNull();
  });

  it("switches to Tier 2: creators, slots, events and the backend's Tier 2 total", async () => {
    render(<OfferEditor offer={offer} />);
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(screen.getByRole("radio", { name: "Tier 2" })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(5);
    expect(screen.getByRole("heading", { name: "Vault slots · 1" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Owned events · 1" })).toBeInTheDocument();
    expect(total().getByText("Tier 2 total")).toBeInTheDocument();
    expect(total().getByText("€66,900.00")).toBeInTheDocument();
  });

  it("keeps creator edits across tiers", async () => {
    render(<OfferEditor offer={offer} />);
    await userEvent.click(screen.getByRole("switch", { name: "Include Mara Stan (mock) in offer" }));
    expect(total().getByText("€27,400.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(total().getByText("€62,400.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Tier 1" }));
    expect(total().getByText("€27,400.00")).toBeInTheDocument();
  });

  it("moves between tiers with the arrow keys", async () => {
    render(<OfferEditor offer={offer} />);
    screen.getByRole("radio", { name: "Tier 1" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "Tier 2" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Tier 2" })).toHaveFocus();
  });

  it("says so when Tier 2 adds nothing", async () => {
    render(<OfferEditor offer={{ ...offer, tier2: { ...offer.tier2, slots: [], internal_assets: [] } }} />);
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(screen.getByText("No Vault slots or owned events fit this brief's Tier 2 budget")).toBeInTheDocument();
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
  });
});
