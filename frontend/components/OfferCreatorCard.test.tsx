import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import type { Offer, OfferCreator } from "@/lib/offer-state";
import { OfferCreatorCard } from "./OfferCreatorCard";

const offer = fixture as Offer;
const byId = (id: number) =>
  [...offer.tier1.creators, ...offer.excluded].find((c) => c.creator_id === id) as OfferCreator;
const TUDOR = byId(2);
const MARA = byId(3);
const ANDA = byId(1);

function editable(creator: OfferCreator, over: { included?: boolean; overBudgetAtRun?: boolean } = {}) {
  const onToggle = vi.fn();
  render(
    <OfferCreatorCard
      variant="editable"
      creator={creator}
      priceCents={Math.round(creator.price_eur * 100)}
      edit={{ included: over.included ?? true, cpmEur: creator.cpm_eur }}
      overBudgetAtRun={over.overBudgetAtRun ?? false}
      onToggle={onToggle}
      onCpmChange={vi.fn()}
      onCpmReset={vi.fn()}
    />,
  );
  return { onToggle };
}

describe("OfferCreatorCard", () => {
  it("shows a clickable badge per finding with evidence", async () => {
    editable(MARA);
    await userEvent.click(screen.getByRole("button", { name: /Soft Warning/ }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Red Bull");
  });

  it("shows a static pill for a finding without evidence", () => {
    editable({
      ...MARA,
      findings: [{ severity: "soft_warning", reason: "Cooldown ends in 9 days", exposure: null }],
    });
    expect(screen.getByText("Soft Warning")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Soft Warning/ })).toBeNull();
    expect(screen.getByText("Cooldown ends in 9 days")).toBeInTheDocument();
  });

  it("shows Clean when there are no findings", () => {
    editable(TUDOR);
    expect(screen.getByText("Clean")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Clean/ })).toBeNull();
  });

  it("toggle calls onToggle", async () => {
    const { onToggle } = editable(TUDOR);
    const toggle = screen.getByRole("switch", { name: `Include ${TUDOR.name} in offer` });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.click(toggle);
    expect(onToggle).toHaveBeenCalledOnce();
  });

  it("shows the price and the CPM slider", () => {
    editable(TUDOR);
    expect(screen.getByText("€8,200.00")).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: `CPM for ${TUDOR.name}` })).toBeInTheDocument();
  });

  it("marks a creator that was over budget at the run", () => {
    editable(TUDOR, { included: false, overBudgetAtRun: true });
    expect(screen.getByText("Over budget at the offer's run")).toBeInTheDocument();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("a left-out card keeps its text at full contrast", () => {
    editable(TUDOR, { included: false });
    const card = screen.getByRole("article", { name: TUDOR.name });
    expect(card.querySelector('[class*="opacity-"]')).toBeNull();
    expect(card.className).toContain("border-dashed");
  });

  it("two findings on the same post both show, with no duplicate-key warning", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const finding = ANDA.findings[0]!;
    const twice = {
      ...ANDA,
      findings: [
        { ...finding, reason: "Ran the rival's paid campaign: blocked for this counter-campaign" },
        { ...finding, reason: "Paid post 6 days ago, inside the 60-day cooldown" },
      ],
    };
    render(<OfferCreatorCard variant="blocked" creator={twice} priceCents={950_000} />);
    expect(screen.getByText(/blocked for this counter-campaign/)).toBeInTheDocument();
    expect(screen.getByText(/inside the 60-day cooldown/)).toBeInTheDocument();
    expect(error.mock.calls.flat().join(" ")).not.toMatch(/same key/);
    error.mockRestore();
  });

  it("the blocked variant has no toggle or slider", async () => {
    render(<OfferCreatorCard variant="blocked" creator={ANDA} priceCents={950_000} />);
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("slider")).toBeNull();
    expect(screen.getByText("€9,500.00")).toBeInTheDocument();
    expect(screen.getByText("Not in total")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Hard Block/ }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Coca-Cola");
  });

  it("shows the creator's audience", () => {
    editable(TUDOR);
    expect(screen.getByText("Estimated · High confidence")).toBeInTheDocument();
    expect(screen.getByText("RO 82%")).toBeInTheDocument();
  });

  it("shows no audience chips without an audience", () => {
    editable({ ...TUDOR, audience: null });
    expect(screen.queryByRole("list", { name: "Audience" })).toBeNull();
  });
});
