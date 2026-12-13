import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import fixture from "../../../contracts/mocks/shared_offer.json";
import type { SharedOffer } from "@/lib/share";
import { PrintButton } from "./PrintButton";
import { SharedOfferSheet } from "./SharedOfferSheet";

const offer = fixture as SharedOffer;

const bodyRows = (table: HTMLElement) => within(table.querySelector("tbody") as HTMLElement).getAllByRole("row");

afterEach(() => {
  vi.restoreAllMocks();
});

describe("SharedOfferSheet", () => {
  it("heads the sheet with the brand and the organization", () => {
    render(<SharedOfferSheet offer={offer} />);
    expect(screen.getByRole("heading", { level: 1, name: "Offer for Pepsi" })).toBeInTheDocument();
    expect(screen.getByText(/Global Records Group \(mock\) · 12 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByText("Soft drinks · January–February 2027 · RO, ages 13–17, 18–24")).toBeInTheDocument();
  });

  it("lists one row per included creator with audience, deliverables, concept and price", () => {
    render(<SharedOfferSheet offer={offer} />);
    const [tier1] = screen.getAllByRole("table");
    const rows = bodyRows(tier1 as HTMLElement);
    expect(rows).toHaveLength(offer.creators.length);
    const tudor = rows[0] as HTMLElement;
    expect(tudor).toHaveTextContent("Tudor Pavel (mock)");
    expect(tudor).toHaveTextContent("Global Records");
    expect(tudor).toHaveTextContent("820K median views");
    expect(tudor).toHaveTextContent(/estimated/);
    expect(tudor).toHaveTextContent("1 × YouTube integration");
    expect(tudor).toHaveTextContent("Tudor tries the zero-sugar challenge");
    expect(tudor).toHaveTextContent("€8,200.00");
    expect(rows[1]).toHaveTextContent("1 × TikTok video");
    expect(rows[2]).toHaveTextContent(/verified/);
    expect(screen.queryByText("Ioana Radu (mock)")).not.toBeInTheDocument();
  });

  it("shows the Tier 1 total to the cent", () => {
    render(<SharedOfferSheet offer={offer} />);
    const total = screen.getByRole("rowheader", { name: "Total, Tier 1" }).closest("tr") as HTMLElement;
    expect(total).toHaveTextContent("€29,500.00");
  });

  it("counts the concepts after the first, and reads On request without any", () => {
    const [first, second, ...rest] = offer.creators;
    const concept = first!.concepts[0]!;
    const more: SharedOffer = {
      ...offer,
      creators: [
        { ...first!, concepts: [concept, { ...concept, title: "Second" }, { ...concept, title: "Third" }] },
        { ...second!, concepts: [] },
        ...rest,
      ],
    };
    render(<SharedOfferSheet offer={more} />);
    const rows = bodyRows(screen.getAllByRole("table")[0] as HTMLElement);
    expect(rows[0]).toHaveTextContent(`${concept.format} · 2 more`);
    expect(rows[0]).not.toHaveTextContent("Second");
    expect(rows[1]).toHaveTextContent("Concept on request");
  });

  it("heads the creator table Creator, Audience, Deliverables, Price", () => {
    render(<SharedOfferSheet offer={offer} />);
    const [tier1] = screen.getAllByRole("table");
    expect(within(tier1 as HTMLElement).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Creator",
      "Audience",
      "Deliverables",
      "Price",
    ]);
  });

  it("lists an edited package with its quantities, and a standard package for an old offer", () => {
    const [first, second, ...rest] = offer.creators;
    const edited: SharedOffer = {
      ...offer,
      creators: [
        {
          ...first!,
          deliverables: [
            { format: "youtube_integration", quantity: 1 },
            { format: "youtube_short", quantity: 2 },
          ],
        },
        { ...second!, deliverables: [{ format: "package", quantity: 1 }] },
        ...rest,
      ],
    };
    render(<SharedOfferSheet offer={edited} />);
    const rows = bodyRows(screen.getAllByRole("table")[0] as HTMLElement);
    expect(rows[0]).toHaveTextContent("1 × YouTube integration, 2 × YouTube Short");
    expect(rows[1]).toHaveTextContent("1 × Standard package");
  });

  it("shows Tier 2 only when there are slots or owned events", () => {
    const { unmount } = render(<SharedOfferSheet offer={offer} />);
    const tier2 = screen.getByRole("region", { name: "Tier 2 extras" });
    expect(tier2).toHaveTextContent("Weekend la mare · scene 6");
    expect(tier2).toHaveTextContent("Beach festival stage branding (mock)");
    expect(within(tier2).getByRole("img", { name: "Pepsi concept preview" })).toBeInTheDocument();
    expect(tier2).toHaveTextContent("€64,500.00");
    unmount();

    render(<SharedOfferSheet offer={{ ...offer, slots: [], internal_assets: [] }} />);
    expect(screen.queryByRole("region", { name: "Tier 2 extras" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("table")).toHaveLength(1);
  });

  it("promises the cooldown, and says nothing without competitors", () => {
    const { unmount } = render(<SharedOfferSheet offer={offer} />);
    expect(
      screen.getByText("Every creator in this offer is free of paid work for Coca-Cola in the last 60 days."),
    ).toBeInTheDocument();
    unmount();

    render(<SharedOfferSheet offer={{ ...offer, competitors: [] }} />);
    expect(screen.queryByText(/free of paid work/)).not.toBeInTheDocument();
  });

  it("lists the terms in the prices, one line each, and no section without any", () => {
    const { unmount } = render(
      <SharedOfferSheet
        offer={{
          ...offer,
          term_lines: [
            { label: "Exclusivity, 3 months", factor: 1.3 },
            { label: "Peak season", factor: 1.2 },
          ],
        }}
      />,
    );
    const terms = screen.getByRole("region", { name: "Terms included in the prices" });
    const lines = within(terms).getAllByRole("listitem");
    expect(lines.map((l) => l.textContent)).toEqual(["Exclusivity, 3 months × 1.3", "Peak season × 1.2"]);
    unmount();

    render(<SharedOfferSheet offer={offer} />);
    expect(screen.queryByRole("region", { name: "Terms included in the prices" })).not.toBeInTheDocument();
  });

  it("shows the projected views and the offer CPM with the projection label (#131)", () => {
    render(<SharedOfferSheet offer={{ ...offer, projected_views: 140_000, cpm_eur: 27.86 }} />);
    const reach = screen.getByRole("group", { name: "Reach" });
    expect(reach).toHaveTextContent("Projected views140K");
    expect(reach).toHaveTextContent("Offer CPM€27.86");
    expect(
      within(reach).getByText("A projection from each creator's median views per post (last 10 posts) times the posts in their package. Creators only."),
    ).toBeInTheDocument();
  });

  it("shows the fixture's figures, and no CPM without views", () => {
    const { unmount } = render(<SharedOfferSheet offer={offer} />);
    expect(screen.getByRole("group", { name: "Reach" })).toHaveTextContent("Offer CPM€11.94");
    unmount();
    render(<SharedOfferSheet offer={{ ...offer, creators: [], projected_views: 0, cpm_eur: null }} />);
    expect(screen.getByRole("group", { name: "Reach" })).toHaveTextContent("Offer CPMno CPM");
  });

  it("shows each line's funnel role against the brief's stage (#131)", () => {
    render(<SharedOfferSheet offer={offer} />);
    expect(screen.getByText("Funnel stage:").parentElement).toHaveTextContent("Funnel stage: Awareness");
    const rows = bodyRows(screen.getAllByRole("table")[0] as HTMLElement);
    expect(within(rows[0] as HTMLElement).getByText("Consideration")).toHaveAttribute("data-serves", "false");
    expect(within(rows[1] as HTMLElement).getByText("Awareness · serves the brief")).toBeInTheDocument();
    const tier2 = screen.getByRole("region", { name: "Tier 2 extras" });
    expect(within(tier2).getByText("Consideration")).toBeInTheDocument(); // the prop slot
    expect(within(tier2).getByText("Awareness · serves the brief")).toBeInTheDocument(); // the event
  });

  it("shows plain chips and no stage line when the brief has no stage (#131)", () => {
    render(<SharedOfferSheet offer={{ ...offer, objective_stage: null }} />);
    expect(screen.queryByText(/Funnel stage/)).not.toBeInTheDocument();
    expect(screen.queryByText(/serves the brief/)).not.toBeInTheDocument();
    expect(document.querySelectorAll("[data-role]").length).toBe(5);
  });

  it("never shows scores, findings or prices of creators left out", () => {
    render(<SharedOfferSheet offer={offer} />);
    expect(screen.queryByText(/match/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/block/i)).not.toBeInTheDocument();
  });

  // The client link carries a code and a link only once the deal is Won: these are such a view.
  const wonView: SharedOffer = {
    ...offer,
    creators: offer.creators.map((c, i) => ({
      ...c,
      code: `CODE${i + 1}`,
      link: `https://example.com/p?utm_source=creator-${i + 1}`,
    })),
  };

  it("puts each creator's tracked link and promo code under the name (#131)", () => {
    render(<SharedOfferSheet offer={wonView} />);
    const [tier1] = screen.getAllByRole("table");
    const first = bodyRows(tier1 as HTMLElement)[0] as HTMLElement;
    expect(first).toHaveTextContent("Tracked link: https://example.com/p?utm_source=creator-1");
    expect(first).toHaveTextContent("Promo code: CODE1");
  });

  it("shows neither before the deal is Won (the fixture is a Sent deal)", () => {
    render(<SharedOfferSheet offer={offer} />);
    expect(screen.queryByText(/Tracked link:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Promo code:/)).not.toBeInTheDocument();
  });

  it("shows the code alone before the landing page", () => {
    const codeOnly = { ...wonView, creators: wonView.creators.map((c) => ({ ...c, link: null })) };
    render(<SharedOfferSheet offer={codeOnly} />);
    expect(screen.queryByText(/Tracked link:/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/Promo code:/)).toHaveLength(offer.creators.length);
  });
});

describe("PrintButton", () => {
  it("prints on click", () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    render(<PrintButton />);
    expect(print).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Print" }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("prints once on mount when auto", () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    const { rerender } = render(<PrintButton auto />);
    // Whether the page had loaded already or loads now, the dialog opens once.
    window.dispatchEvent(new Event("load"));
    rerender(<PrintButton auto />);
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("is hidden in print", () => {
    vi.spyOn(window, "print").mockImplementation(() => {});
    render(<PrintButton />);
    expect(screen.getByRole("button", { name: "Print" })).toHaveClass("no-print");
  });
});
