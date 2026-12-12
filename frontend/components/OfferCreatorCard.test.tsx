import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import { isFeePriced, type Offer, type OfferCreator } from "@/lib/offer-state";
import { feeRange } from "@/lib/pricing";
import { OfferCreatorCard } from "./OfferCreatorCard";

const offer = fixture as Offer;
const byId = (id: number) =>
  [...offer.tier1.creators, ...offer.excluded].find((c) => c.creator_id === id) as OfferCreator;
const TUDOR = byId(2);
const MARA = byId(3);
const ANDA = byId(1);
const INNA: OfferCreator = {
  ...byId(10),
  name: "INNA",
  price_eur: 125000,
  price_build: {
    mode: "premium",
    base_eur: 25000,
    base_cpm_eur: null,
    category: "betting",
    category_factor: 5,
    factor_source: "creator",
    partner_factor: 1,
  },
};

function editable(
  creator: OfferCreator,
  over: { included?: boolean; overBudgetAtRun?: boolean; feeEur?: number } = {},
) {
  const onToggle = vi.fn();
  const onFeeChange = vi.fn();
  const runFee = isFeePriced(creator) ? (creator.price_build?.base_eur ?? null) : null;
  render(
    <OfferCreatorCard
      variant="editable"
      creator={creator}
      priceCents={Math.round(creator.price_eur * 100)}
      edit={{
        included: over.included ?? true,
        cpmEur: creator.cpm_eur,
        feeEur: runFee === null ? null : (over.feeEur ?? runFee),
      }}
      overBudgetAtRun={over.overBudgetAtRun ?? false}
      onToggle={onToggle}
      onCpmChange={vi.fn()}
      onCpmReset={vi.fn()}
      onFeeChange={onFeeChange}
      onFeeReset={vi.fn()}
    />,
  );
  return { onToggle, onFeeChange };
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

  describe("match parts", () => {
    it("shows each part out of 100, and no data where there is none", () => {
      editable({ ...TUDOR, score_parts: { audience_fit: 0.79, engagement_momentum: 0.33 } });
      const parts = within(screen.getByRole("list", { name: "Match parts" }));
      expect(parts.getByRole("meter", { name: "Audience match" })).toHaveAttribute("aria-valuenow", "79");
      expect(parts.getByRole("meter", { name: "Momentum match" })).toHaveAttribute("aria-valuenow", "33");
      expect(parts.getByText("79")).toBeInTheDocument();
      expect(parts.getByText("33")).toBeInTheDocument();
      expect(parts.getAllByText("no data")).toHaveLength(2);
      expect(parts.getAllByRole("meter")).toHaveLength(2);
    });
  });

  describe("concepts", () => {
    const concept = (n: number) => ({
      title: `Concept ${n}`,
      hook: `Hook ${n}`,
      format: `Short ${n}`,
      beats: [`Beat ${n}a`, `Beat ${n}b`],
      quoted_snippet_id: `snippet-${n}`,
    });

    it("folds the concepts under a summary in the creator's voice", async () => {
      editable({ ...TUDOR, name: "Costi Max", concepts: [concept(1), concept(2), concept(3)] });
      const summary = screen.getByText("3 concepts in Costi's voice");
      const details = summary.closest("details")!;
      expect(details).not.toHaveAttribute("open");
      await userEvent.click(summary);
      expect(details).toHaveAttribute("open");
      for (const n of [1, 2, 3]) {
        expect(within(details).getByText(`Concept ${n}`)).toBeInTheDocument();
        expect(within(details).getByText(`Hook ${n}`)).toBeInTheDocument();
        expect(within(details).getByText(`Short ${n}`)).toBeInTheDocument();
        expect(within(details).getByText(`Beat ${n}a`)).toBeInTheDocument();
        expect(within(details).getByText(`Beat ${n}b`)).toBeInTheDocument();
      }
    });

    it("shows nothing without concepts", () => {
      editable({ ...TUDOR, concepts: [] });
      expect(screen.getByRole("article").querySelector("details")).toBeNull();
    });
  });

  describe("fee slider", () => {
    it("a base-fee creator moves the fee on feeRange", () => {
      const { onFeeChange } = editable(INNA);
      const slider = screen.getByRole("slider", { name: "Fee for INNA" });
      const { min, max, step } = feeRange(25_000);
      expect(slider).toHaveAttribute("min", String(min));
      expect(slider).toHaveAttribute("max", String(max));
      expect(slider).toHaveAttribute("step", String(step));
      expect(screen.getByText("Fee €25,000.00")).toBeInTheDocument();
      expect(screen.queryByRole("slider", { name: "CPM for INNA" })).toBeNull();
      fireEvent.change(slider, { target: { value: "26000" } });
      expect(onFeeChange).toHaveBeenCalledWith(26_000);
    });

    it("a CPM creator keeps the CPM slider", () => {
      editable(TUDOR);
      expect(screen.getByRole("slider", { name: `CPM for ${TUDOR.name}` })).toBeInTheDocument();
      expect(screen.queryByRole("slider", { name: /^Fee for/ })).toBeNull();
    });

    it("an offer saved before the build-up keeps the CPM slider, even when premium", () => {
      editable({ ...INNA, pricing_mode: "premium", price_build: null });
      expect(screen.getByRole("slider", { name: "CPM for INNA" })).toBeInTheDocument();
    });
  });

  describe("price build-up", () => {
    const build = () => screen.queryByRole("list", { name: "How the price is built" });

    it("a base fee with the creator's own rule", () => {
      editable(INNA);
      const lines = within(build()!).getAllByRole("listitem");
      expect(lines.map((li) => li.textContent)).toEqual([
        "€25,000.00base fee",
        "× 5 bettingINNA's own rule",
      ]);
      expect(screen.getByText("INNA's own rule")).toBeInTheDocument();
    });

    it("views × CPM with an organization default and a partner brand", () => {
      const ioana = byId(5);
      editable({ ...ioana, price_build: { ...ioana.price_build!, partner_factor: 0.9 } });
      expect(within(build()!).getByText("300K views × €6.40 CPM")).toBeInTheDocument();
      expect(within(build()!).getByText("organization default")).toBeInTheDocument();
      expect(within(build()!).getByText("× 0.9 ecosystem partner")).toBeInTheDocument();
      expect(within(build()!).getByText("partner discount")).toBeInTheDocument();
    });

    it("an offer saved before the build-up shows the price alone", () => {
      editable({ ...TUDOR, price_build: null });
      expect(build()).toBeNull();
      expect(screen.getByText("€8,200.00")).toBeInTheDocument();
    });

    it("says the price was edited while the slider is off the offer's CPM", () => {
      render(
        <OfferCreatorCard
          variant="editable"
          creator={TUDOR}
          priceCents={900_000}
          edit={{ included: true, cpmEur: TUDOR.cpm_eur + 1, feeEur: null }}
          overBudgetAtRun={false}
          onToggle={vi.fn()}
          onCpmChange={vi.fn()}
          onCpmReset={vi.fn()}
          onFeeChange={vi.fn()}
          onFeeReset={vi.fn()}
        />,
      );
      expect(screen.getByText("Price edited with the slider")).toBeInTheDocument();
      expect(build()).toBeNull();
    });

    it("says the price was edited while the fee is off the offer's fee", () => {
      editable(INNA, { feeEur: 30_000 });
      expect(screen.getByText("Price edited with the slider")).toBeInTheDocument();
      expect(build()).toBeNull();
    });

    it("the blocked variant shows the build-up too", () => {
      render(<OfferCreatorCard variant="blocked" creator={INNA} priceCents={12_500_000} />);
      expect(within(build()!).getByText("INNA's own rule")).toBeInTheDocument();
    });
  });
});
