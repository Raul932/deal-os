import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import type { TermLine } from "@/lib/deal-terms";
import { runPackage } from "@/lib/deliverables";
import type { Offer, OfferCreator } from "@/lib/offer-state";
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
  over: {
    included?: boolean;
    benchedAtRun?: boolean;
    deliverables?: Record<string, number>;
    priceCents?: number;
    packageCents?: number;
    terms?: TermLine[];
    cpmEur?: number;
    cpmCents?: number | null;
    highCpm?: boolean;
    role?: "awareness" | "consideration" | "conversion" | null;
    serves?: boolean;
  } = {},
) {
  const onToggle = vi.fn();
  const onQuantity = vi.fn();
  const unitCents = Math.round(creator.price_eur * 100);
  render(
    <OfferCreatorCard
      variant="editable"
      creator={creator}
      priceCents={over.priceCents ?? unitCents}
      unitPriceCents={unitCents}
      packageCents={over.packageCents}
      terms={over.terms}
      cpmCents={over.cpmCents}
      highCpm={over.highCpm}
      role={over.role}
      serves={over.serves}
      edit={{
        included: over.included ?? true,
        cpmEur: over.cpmEur ?? creator.cpm_eur,
        feeEur: null,
        deliverables: over.deliverables ?? runPackage(creator),
      }}
      benchedAtRun={over.benchedAtRun ?? false}
      onToggle={onToggle}
      onCpmChange={vi.fn()}
      onCpmReset={vi.fn()}
      onFeeChange={vi.fn()}
      onFeeReset={vi.fn()}
      onQuantity={onQuantity}
    />,
  );
  return { onToggle, onQuantity };
}

describe("OfferCreatorCard funnel role (#131)", () => {
  it("shows the role chip, marked when it serves the brief", () => {
    editable(MARA, { role: "awareness", serves: true });
    const card = screen.getByRole("article", { name: MARA.name });
    expect(within(card).getByText("Awareness · serves the brief")).toHaveAttribute("data-serves", "true");
  });

  it("shows the plain role when it is not the brief's stage", () => {
    editable(TUDOR, { role: "consideration" });
    expect(screen.getByText("Consideration")).toHaveAttribute("data-serves", "false");
  });

  it("shows no chip without a role", () => {
    editable(TUDOR);
    expect(document.querySelector("[data-role]")).toBeNull();
  });
});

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
    editable({ ...TUDOR, bench_reason: "over_budget" }, { included: false, benchedAtRun: true });
    expect(screen.getByText("Over budget at the offer's run")).toBeInTheDocument();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("says why the run benched a creator", () => {
    editable({ ...TUDOR, bench_reason: "weak_fit" }, { included: false, benchedAtRun: true });
    expect(screen.getByText("Weak fit for this brief")).toBeInTheDocument();
  });

  it("an offer saved before bench reasons reads over budget", () => {
    editable({ ...TUDOR, bench_reason: null }, { included: false, benchedAtRun: true });
    expect(screen.getByText("Over budget at the offer's run")).toBeInTheDocument();
  });

  it("an included creator shows no bench reason", () => {
    editable({ ...TUDOR, bench_reason: "weak_fit" });
    expect(screen.queryByText("Weak fit for this brief")).toBeNull();
  });

  it("shows the brand fit and the model's reason", () => {
    editable({ ...TUDOR, brand_fit: 8, brand_fit_reason: "Tudor's fans are the Gen Z drinkers Pepsi wants." });
    expect(screen.getByText("Brand fit 8 / 10")).toBeInTheDocument();
    expect(screen.getByText("Tudor's fans are the Gen Z drinkers Pepsi wants.")).toBeInTheDocument();
  });

  it("shows no brand fit when the run had none", () => {
    editable({ ...TUDOR, brand_fit: null, brand_fit_reason: null });
    expect(screen.queryByText(/^Brand fit \d+ \/ 10$/)).toBeNull();
  });

  it("a left-out card keeps its text at full contrast", () => {
    editable(TUDOR, { included: false });
    const card = screen.getByRole("article", { name: TUDOR.name });
    // Only a plain opacity class dims text: the disabled: variant on a − button does not.
    const dimmed = [...card.querySelectorAll("*")].filter((el) =>
      [...el.classList].some((c) => c.startsWith("opacity-")),
    );
    expect(dimmed).toEqual([]);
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

  it("shows no audience chips without an audience, and says so", () => {
    editable({ ...TUDOR, audience: null });
    expect(screen.queryByRole("list", { name: "Audience" })).toBeNull();
    expect(screen.getByText("No audience data")).toBeInTheDocument();
  });

  it("says nothing about missing audience data when there is an audience", () => {
    editable(TUDOR);
    expect(screen.queryByText("No audience data")).toBeNull();
  });

  describe("match parts", () => {
    it("shows each part out of 100, and no data where there is none", () => {
      editable({ ...TUDOR, score_parts: { audience_fit: 0.79, engagement_momentum: 0.33 } });
      const parts = within(screen.getByRole("list", { name: "Match parts" }));
      expect(parts.getByRole("meter", { name: "Audience match" })).toHaveAttribute("aria-valuenow", "79");
      expect(parts.getByRole("meter", { name: "Momentum match" })).toHaveAttribute("aria-valuenow", "33");
      expect(parts.getByText("79")).toBeInTheDocument();
      expect(parts.getByText("33")).toBeInTheDocument();
      expect(parts.getAllByText("no data")).toHaveLength(3);
      expect(parts.getAllByRole("meter")).toHaveLength(2);
    });

    it("lists brand fit first, then audience, momentum, category and tone", () => {
      editable({ ...TUDOR, score_parts: { ...TUDOR.score_parts, brand_fit: 0.8 } });
      const parts = within(screen.getByRole("list", { name: "Match parts" }));
      const labels = parts.getAllByRole("listitem").map((li) => li.firstElementChild?.textContent);
      expect(labels).toEqual(["Brand fit", "Audience", "Momentum", "Category", "Tone"]);
      expect(parts.getByRole("meter", { name: "Brand fit match" })).toHaveAttribute("aria-valuenow", "80");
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
          creator={INNA}
          priceCents={12_000_000}
          unitPriceCents={12_000_000}
          edit={{ included: true, cpmEur: INNA.cpm_eur + 1, feeEur: null, deliverables: runPackage(INNA) }}
          benchedAtRun={false}
          onToggle={vi.fn()}
          onCpmChange={vi.fn()}
          onCpmReset={vi.fn()}
          onFeeChange={vi.fn()}
          onFeeReset={vi.fn()}
          onQuantity={vi.fn()}
        />,
      );
      expect(screen.getByText("Price edited with the slider")).toBeInTheDocument();
      expect(build()).toBeNull();
    });

    it("the blocked variant shows the build-up too", () => {
      render(<OfferCreatorCard variant="blocked" creator={INNA} priceCents={12_500_000} />);
      expect(within(build()!).getByText("INNA's own rule")).toBeInTheDocument();
    });
  });

  describe("deliverables (#131)", () => {
    it("shows the run's package in the editor", async () => {
      const { onQuantity } = editable(TUDOR);
      const group = within(screen.getByRole("group", { name: `Deliverables for ${TUDOR.name}` }));
      expect(group.getByText("YouTube integration")).toBeInTheDocument();
      expect(group.getByText("main format · full price")).toBeInTheDocument();
      await userEvent.click(group.getByRole("button", { name: "One more YouTube integration" }));
      expect(onQuantity).toHaveBeenCalledWith("youtube_integration", 2);
    });

    it("adds the deliverables line to the build-up when the package changed", () => {
      editable(TUDOR, { deliverables: { youtube_integration: 1, youtube_short: 1 }, priceCents: 1_025_000 });
      const build = screen.getByRole("list", { name: "How the price is built" });
      expect(within(build).getByText("× 1.25 deliverables = €10,250.00")).toBeInTheDocument();
      expect(within(build).getByText("1 integration + 1 Short")).toBeInTheDocument();
    });

    it("the deliverables line shows the package before the terms, then one line per term", () => {
      editable(TUDOR, {
        deliverables: { youtube_integration: 1, youtube_short: 1 },
        packageCents: 1_025_000,
        priceCents: 1_332_500,
        terms: [{ label: "Exclusivity, 3 months", factor: 1.3 }],
      });
      expect(screen.getByText("€13,325.00")).toBeInTheDocument();
      const build = within(screen.getByRole("list", { name: "How the price is built" }));
      expect(build.getByText("× 1.25 deliverables = €10,250.00")).toBeInTheDocument();
      expect(build.getByText("× 1.3 exclusivity, 3 months")).toBeInTheDocument();
      expect(build.getByText("deal term")).toBeInTheDocument();
    });

    it("an offer saved before deliverables shows one standard package and no editor", () => {
      editable({ ...TUDOR, formats: [], deliverables: [] });
      expect(screen.getByText("1 × Standard package")).toBeInTheDocument();
      expect(screen.queryByRole("group", { name: /Deliverables/ })).toBeNull();
      expect(screen.queryByRole("combobox", { name: "Add a deliverable" })).toBeNull();
    });
  });

  describe("deal terms (#131)", () => {
    it("adds one build-up line per set term", () => {
      editable(TUDOR, {
        terms: [
          { label: "Usage rights", factor: 1.3 },
          { label: "Peak season", factor: 1.2 },
        ],
      });
      const build = within(screen.getByRole("list", { name: "How the price is built" }));
      expect(build.getByText("× 1.3 usage rights")).toBeInTheDocument();
      expect(build.getByText("× 1.2 peak season")).toBeInTheDocument();
    });

    it("shows no term line when no term is set", () => {
      editable(TUDOR);
      expect(screen.queryByText("deal term")).toBeNull();
    });

    it("keeps the term lines when the price was edited with the slider", () => {
      editable(TUDOR, { cpmEur: TUDOR.cpm_eur + 1, terms: [{ label: "Peak season", factor: 1.2 }] });
      expect(screen.getByText("Price edited with the slider")).toBeInTheDocument();
      expect(screen.getByText("× 1.2 peak season")).toBeInTheDocument();
    });
  });

  describe("reach (#131)", () => {
    it("shows the CPM its price works out to", () => {
      editable(TUDOR, { cpmCents: 3500 });
      expect(screen.getByText("€35.00 CPM at this price")).toBeInTheDocument();
      expect(screen.queryByText("High price for the reach")).toBeNull();
    });

    it("says High price for the reach only when flagged", () => {
      editable(TUDOR, { cpmCents: 3500, highCpm: true });
      expect(screen.getByText("High price for the reach")).toBeInTheDocument();
    });

    it("shows no CPM line without views", () => {
      editable(TUDOR, { cpmCents: null, highCpm: true });
      expect(screen.queryByText(/CPM at this price/)).toBeNull();
      expect(screen.queryByText("High price for the reach")).toBeNull();
    });
  });
  });

  it("lists why this creator is in Tier 1", () => {
    editable(TUDOR);
    const why = screen.getByRole("list", { name: "Why this creator" });
    const items = within(why).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual(TUDOR.why);
    expect(items.length).toBeGreaterThan(0);
  });

  it("shows no why list next to a bench reason", () => {
    editable(
      { ...TUDOR, bench_reason: "weak_fit", why: ["Audience fit 78%: 18-24, RO"] },
      { included: false, benchedAtRun: true },
    );
    expect(screen.getByText("Weak fit for this brief")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Why this creator" })).toBeNull();
  });

  it("shows no why list without reasons or on a blocked creator", () => {
    const { unmount } = render(
      <OfferCreatorCard
        variant="blocked"
        creator={{ ...ANDA, why: ["Audience fit 90%: 18-24, RO"] }}
        priceCents={950_000}
      />,
    );
    expect(screen.queryByRole("list", { name: "Why this creator" })).toBeNull();
    unmount();
    editable({ ...TUDOR, why: [] });
    expect(screen.queryByRole("list", { name: "Why this creator" })).toBeNull();
  });
});
