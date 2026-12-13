import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Totals } from "@/lib/offer-state";
import { OfferTotals, type OfferTotalsProps } from "./OfferTotals";

const base: Totals = {
  tier: 1,
  totalCents: 3_190_000,
  includedCount: 4,
  editableCount: 4,
  budgetCents: 4_000_000,
  remainingCents: 810_000,
  projectedViews: 140_000,
  cpmCents: 2786,
};

function renderTotals(props: Partial<OfferTotalsProps> = {}) {
  const all: OfferTotalsProps = {
    totals: base,
    blockedCount: 2,
    unsaved: 0,
    saving: false,
    saveError: null,
    differsFromRun: false,
    onSave: vi.fn(),
    onDiscard: vi.fn(),
    onClearEdits: vi.fn(),
    ...props,
  };
  return { ...render(<OfferTotals {...all} />), props: all };
}

describe("OfferTotals", () => {
  it("shows total, budget, what is left and the counts", () => {
    renderTotals();
    expect(screen.getByText("€31,900.00")).toBeInTheDocument();
    expect(screen.getByText("of €40,000.00 budget")).toBeInTheDocument();
    expect(screen.getByText("€8,100.00 left")).toBeInTheDocument();
    expect(screen.getByText("4 of 4 in the offer · 2 blocked")).toBeInTheDocument();
  });

  it("draws the budget meter", () => {
    renderTotals({ totals: { ...base, totalCents: 3_960_000, remainingCents: 40_000 } });
    const meter = screen.getByRole("meter", { name: "Share of the budget" });
    expect(meter).toHaveAttribute("aria-valuenow", "99");
    expect(meter).toHaveAttribute("data-state", "within");
  });

  it("shows over budget with an icon, text and a full meter", () => {
    const { container } = renderTotals({ totals: { ...base, totalCents: 4_190_000, remainingCents: -190_000 } });
    expect(screen.getByText("€1,900.00 over budget")).toBeInTheDocument();
    const meter = screen.getByRole("meter");
    expect(meter).toHaveAttribute("data-state", "over");
    expect(meter).toHaveAttribute("aria-valuenow", "100");
    const line = container.querySelector('p[data-state="over"]');
    expect(line?.querySelector("svg")).not.toBeNull();
  });

  it("without a budget shows only the total, no meter", () => {
    const { container } = renderTotals({ totals: { ...base, budgetCents: null, remainingCents: null } });
    expect(screen.getByText("€31,900.00")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).toBeNull();
    expect(container.textContent).not.toMatch(/budget|left|NaN/);
  });

  it("says All changes saved and offers no Save with nothing unsaved", () => {
    renderTotals();
    expect(screen.getByText("All changes saved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
  });

  it("counts unsaved changes and offers Save and Discard", async () => {
    const { props } = renderTotals({ unsaved: 2 });
    expect(screen.getByText("2 unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(props.onSave).toHaveBeenCalledOnce();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(props.onDiscard).toHaveBeenCalledOnce();
  });

  it("says 1 unsaved change in the singular", () => {
    renderTotals({ unsaved: 1 });
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
  });

  it("disables Save while saving", () => {
    renderTotals({ unsaved: 1, saving: true });
    expect(screen.getByRole("button", { name: "Saving" })).toBeDisabled();
  });

  it("shows a save error as an alert", () => {
    renderTotals({ unsaved: 1, saveError: "Not saved: 7 cannot be edited in this offer" });
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved: 7 cannot be edited in this offer");
  });

  it("offers Back to the run's offer only when the screen differs from the run", async () => {
    renderTotals();
    expect(screen.queryByRole("button", { name: "Back to the run's offer" })).toBeNull();
    const { props } = renderTotals({ differsFromRun: true });
    await userEvent.click(screen.getByRole("button", { name: "Back to the run's offer" }));
    expect(props.onClearEdits).toHaveBeenCalledOnce();
  });

  it("announces the total", () => {
    renderTotals();
    expect(screen.getByText("€31,900.00").closest('[aria-live="polite"]')).not.toBeNull();
  });

  it("names the tier it totals", () => {
    renderTotals();
    expect(screen.getByRole("heading", { name: "Tier 1 total" })).toBeInTheDocument();
  });

  it("shows the projected views and the offer CPM with the projection label (#131)", () => {
    renderTotals();
    const reach = screen.getByRole("group", { name: "Reach" });
    expect(reach).toHaveTextContent("Projected views140K");
    expect(reach).toHaveTextContent("Offer CPM€27.86");
    expect(
      screen.getByText("A projection from each creator's median views per post (last 10 posts) times the posts in their package. Creators only."),
    ).toBeInTheDocument();
  });

  it("says no CPM when no included creator has views", () => {
    renderTotals({ totals: { ...base, projectedViews: 0, cpmCents: null } });
    const reach = screen.getByRole("group", { name: "Reach" });
    expect(reach).toHaveTextContent("Projected views0");
    expect(reach).toHaveTextContent("Offer CPMno CPM");
  });

  it("on Tier 2 shows the budget but no meter and no left or over line", () => {
    renderTotals({ totals: { ...base, tier: 2, totalCents: 6_690_000, remainingCents: -2_690_000 } });
    expect(screen.getByRole("heading", { name: "Tier 2 total" })).toBeInTheDocument();
    expect(screen.getByText("€66,900.00")).toBeInTheDocument();
    expect(screen.getByText("of €40,000.00 budget")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.queryByText(/over budget|left$/)).toBeNull();
  });

  it("says how many lines serve the brief's stage (#131)", () => {
    renderTotals({ funnel: { serving: 1, lines: 3, stage: "awareness" } });
    expect(screen.getByText("1 of 3 lines serve awareness")).toBeInTheDocument();
  });

  it("has no count line when the brief has no stage (#131)", () => {
    renderTotals({ funnel: null });
    expect(screen.queryByText(/lines? serves?/)).toBeNull();
  });
});
