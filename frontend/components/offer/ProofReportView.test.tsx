import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import fixture from "../../../contracts/mocks/proof_report.json";
import type { ProofReport } from "@/lib/results";
import { ProofReportView } from "./ProofReportView";

const base = fixture as ProofReport;

/** €5,687.50 over 182,000 views = €31.25; over the 100,000 projected = €56.88 (the backend's). */
const youtube: ProofReport = {
  ...base,
  views: 182_000,
  likes: 5_200,
  comments: 310,
  projected_views: 100_000,
  price_eur: 5687.5,
  actual_cpm_eur: 31.25,
  projected_cpm_eur: 56.88,
  link_found: true,
  code_found: true,
  tracking_quote: "Codul MAJII7 la checkout [promo code]",
  messages: [
    { message: "Pepsi Max: gust maxim, zero zahăr", found: true, quote: "pepsi max gust maxim", timestamp_sec: 23 },
    { message: "Disponibil în Kaufland", found: false, quote: null, timestamp_sec: null },
  ],
  notes: [],
};

const tile = (label: string) => screen.getByText(label).closest("div") as HTMLElement;

describe("ProofReportView", () => {
  it("shows the four tiles against the projection", () => {
    render(<ProofReportView report={youtube} />);
    expect(tile("Actual views")).toHaveTextContent("182K");
    expect(tile("Actual views")).toHaveTextContent("projected 100K");
    expect(tile("Actual CPM")).toHaveTextContent("€31.25");
    expect(tile("Actual CPM")).toHaveTextContent("projected €56.88");
    expect(tile("Likes")).toHaveTextContent("5.2K");
    expect(tile("Comments")).toHaveTextContent("310");
    expect(screen.getByText("Figures as the platform reported them at check time.")).toBeInTheDocument();
  });

  it("says what the post carries: tracking, disclosure and each message", () => {
    render(<ProofReportView report={youtube} />);
    expect(screen.getByText("Link found · code found")).toBeInTheDocument();
    expect(screen.getByText(/Codul MAJII7 la checkout/)).toBeInTheDocument();
    expect(screen.getByText("Disclosure found")).toBeInTheDocument();
    expect(screen.getByText("Message found at 0:23")).toBeInTheDocument();
    expect(screen.getByText("Message not found")).toBeInTheDocument();
  });

  it("shows the two comment splits and the ledger line", () => {
    render(<ProofReportView report={youtube} />);
    expect(screen.getByText(/Comments about the sponsor · 40/)).toBeInTheDocument();
    expect(screen.getByText(/Comments about the creator · 80/)).toBeInTheDocument();
    expect(screen.getByText("60% positive · 30% neutral · 10% negative")).toBeInTheDocument();
    expect(screen.getByText(/Added to the brand-safety ledger: paid Pepsi post/)).toBeInTheDocument();
  });

  it("a TikTok report shows its note and no comment splits", () => {
    const tiktok: ProofReport = {
      ...youtube,
      platform: "tiktok",
      likes: null,
      sponsor_sentiment: null,
      creator_sentiment: null,
      new_exposure: null,
      disclosure_found: false,
      disclosure_term: null,
      actual_cpm_eur: null,
      notes: ["No transcript or comment sentiment for TikTok"],
    };
    render(<ProofReportView report={tiktok} />);
    expect(within(screen.getByRole("list", { name: "Notes" })).getByText(
      "No transcript or comment sentiment for TikTok",
    )).toBeInTheDocument();
    expect(screen.queryByText(/Comments about the/)).toBeNull();
    expect(screen.queryByText(/brand-safety ledger/)).toBeNull();
    expect(tile("Likes")).toHaveTextContent("—");
    expect(tile("Actual CPM")).toHaveTextContent("—");
    expect(screen.getByText("No disclosure found")).toBeInTheDocument();
    expect(screen.getByText(/TikTok ·/)).toBeInTheDocument();
  });
});
