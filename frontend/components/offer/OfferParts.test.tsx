import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import fixture from "../../../contracts/mocks/offer.json";
import type { Offer, OfferCreator } from "@/lib/offer-state";
import { BenchRow } from "./BenchRow";
import { BlockedRow } from "./BlockedRow";
import { BriefSummary } from "./BriefSummary";
import { DealActivity } from "./DealActivity";
import { DealHeader } from "./DealHeader";

const offer = fixture as Offer;
const sorina = offer.tier1.creators.find((c) => c.creator_id === 10) as OfferCreator;
const [anda, cristi] = offer.excluded as [OfferCreator, OfferCreator];

const term = (label: string) => {
  const dt = screen.getByText(label, { selector: "dt" });
  const dd = dt.nextElementSibling;
  if (!dd) throw new Error(`no value for ${label}`);
  return dd;
};

describe("BriefSummary", () => {
  it("shows what the brief asked for", () => {
    render(<BriefSummary offer={offer} />);
    expect(screen.getByRole("heading", { name: "The brief" })).toBeInTheDocument();
    expect(term("Budget")).toHaveTextContent("€40,000.00");
    expect(term("Audience")).toHaveTextContent("13-17, 18-24 · RO");
    expect(term("Timeline")).toHaveTextContent("January–February 2027");
    expect(term("Objectives")).toHaveTextContent("Reach Gen Z on YouTube and TikTok");
    expect(term("Mandatory messages")).toHaveTextContent("Pepsi Max: gust maxim, zero zahăr");
    expect(term("Excludes")).toHaveTextContent("Creators with a paid soft-drink deal");
    expect(term("Competitors")).toHaveTextContent("Coca-Cola · 60-day cooldown");
  });

  it("labels a category default target, not the brand's own audience (#159)", () => {
    const radar: Offer = {
      ...offer,
      parsed_brief: { ...offer.parsed_brief, target_default: "beauty" },
    };
    render(<BriefSummary offer={radar} />);
    expect(term("Audience")).toHaveTextContent(
      "default for beauty, not the brand's measured audience",
    );
  });

  it("reads Not stated for what the brief left out", () => {
    const empty: Offer = {
      ...offer,
      competitors: [],
      parsed_brief: { ...offer.parsed_brief, timeline: "", budget_eur: null, objectives: [] },
    };
    render(<BriefSummary offer={empty} />);
    expect(term("Timeline")).toHaveTextContent("Not stated");
    expect(term("Budget")).toHaveTextContent("Not stated");
    expect(term("Objectives")).toHaveTextContent("Not stated");
    expect(term("Competitors")).toHaveTextContent("Not stated");
  });
});

describe("BenchRow", () => {
  it("says how far over the budget adding goes", () => {
    render(<BenchRow creator={sorina} priceCents={1_500_000} effectCents={-360_000} onAdd={vi.fn()} />);
    expect(screen.getByText("€3,600.00 over budget")).toBeInTheDocument();
    expect(screen.getByText("€15,000.00")).toBeInTheDocument();
  });

  it("says what is left after adding", () => {
    render(<BenchRow creator={sorina} priceCents={1_500_000} effectCents={40_000} onAdd={vi.fn()} />);
    expect(screen.getByText("€400.00 left")).toBeInTheDocument();
  });

  it("shows no budget effect without a budget", () => {
    render(<BenchRow creator={sorina} priceCents={1_500_000} effectCents={null} onAdd={vi.fn()} />);
    expect(screen.queryByText(/over budget|left/)).toBeNull();
  });

  it("says why the run left the creator out", () => {
    const { rerender } = render(
      <BenchRow creator={{ ...sorina, bench_reason: "weak_fit" }} priceCents={1_500_000} effectCents={null} onAdd={vi.fn()} />,
    );
    expect(screen.getByText("Weak fit for this brief")).toBeInTheDocument();
    rerender(
      <BenchRow creator={{ ...sorina, bench_reason: "not_needed" }} priceCents={1_500_000} effectCents={null} onAdd={vi.fn()} />,
    );
    expect(screen.getByText("Fits, but the list was full")).toBeInTheDocument();
    rerender(<BenchRow creator={{ ...sorina, bench_reason: null }} priceCents={1_500_000} effectCents={null} onAdd={vi.fn()} />);
    expect(screen.getByText("Over budget at the offer's run")).toBeInTheDocument();
  });

  it("gives no run reason for a creator the run included", () => {
    render(
      <BenchRow
        creator={{ ...sorina, included: true, bench_reason: null }}
        priceCents={1_500_000}
        effectCents={null}
        onAdd={vi.fn()}
      />,
    );
    expect(screen.queryByText("Over budget at the offer's run")).toBeNull();
  });

  it("adds the creator", async () => {
    const onAdd = vi.fn();
    render(<BenchRow creator={sorina} priceCents={1_500_000} effectCents={null} onAdd={onAdd} />);
    await userEvent.click(screen.getByRole("button", { name: "Add Sorina Vlad (mock) to the offer" }));
    expect(onAdd).toHaveBeenCalledOnce();
  });
});

describe("BlockedRow", () => {
  it("shows the reason and a badge that opens the evidence", () => {
    render(<BlockedRow creator={anda} />);
    expect(screen.getByText("Paid Coca-Cola post on 2026-11-02: cooldown runs until 2027-01-01")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Hard block/i })).toBeInTheDocument();
  });

  it("shows a pill when the finding has no post", () => {
    render(<BlockedRow creator={cristi} />);
    expect(screen.getByText("Cristi Pop (mock) does not work with soft_drinks brands")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("DealActivity", () => {
  it("lists the events newest first", () => {
    render(<DealActivity events={offer.events} />);
    const items = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(items.map((li) => li.querySelector("p")?.textContent)).toEqual([
      "Status set to Sent",
      "Saved: Ioana Radu (mock) removed · total €29,500.00",
      "Offer built from a brief: 5 creators fit, 2 blocked",
    ]);
  });
});

describe("DealHeader", () => {
  it("shows the brand, category, id and where it came from", () => {
    render(<DealHeader offer={offer} status="sent" onStatus={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pepsi · Soft drinks · Offer #1");
    expect(screen.getByText(/From a brief/)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Status" })).toHaveValue("sent");
  });

  it("calls onStatus when the status changes", async () => {
    const onStatus = vi.fn();
    render(<DealHeader offer={offer} status="draft" onStatus={onStatus} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Status" }), "sent");
    expect(onStatus).toHaveBeenCalledWith("sent");
  });

  it("tags a Radar offer", () => {
    render(<DealHeader offer={{ ...offer, source: "radar" }} status="draft" onStatus={vi.fn()} />);
    expect(screen.getByText("Radar")).toBeInTheDocument();
    expect(screen.getByText(/From the Radar/)).toBeInTheDocument();
  });
});
