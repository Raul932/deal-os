import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Totals } from "@/lib/offer-state";
import { OfferTotals } from "./OfferTotals";

const base: Totals = {
  tier: 1,
  totalCents: 3_190_000,
  includedCount: 4,
  editableCount: 4,
  budgetCents: 4_000_000,
  remainingCents: 810_000,
};

describe("OfferTotals", () => {
  it("shows total, budget and what is left", () => {
    render(<OfferTotals totals={base} edited={false} onResetAll={vi.fn()} />);
    expect(screen.getByText("€31,900.00")).toBeInTheDocument();
    expect(screen.getByText("of €40,000.00 budget")).toBeInTheDocument();
    expect(screen.getByText("€8,100.00 left")).toBeInTheDocument();
    expect(screen.getByText("4 of 4 included")).toBeInTheDocument();
  });

  it("shows over budget with an icon and text", () => {
    const { container } = render(
      <OfferTotals totals={{ ...base, remainingCents: -190_000 }} edited={false} onResetAll={vi.fn()} />,
    );
    expect(screen.getByText("€1,900.00 over budget")).toBeInTheDocument();
    const over = container.querySelector('[data-state="over"]');
    expect(over?.querySelector("svg")).not.toBeNull();
  });

  it("without a budget shows only the total", () => {
    const { container } = render(
      <OfferTotals
        totals={{ ...base, budgetCents: null, remainingCents: null }}
        edited={false}
        onResetAll={vi.fn()}
      />,
    );
    expect(screen.getByText("€31,900.00")).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/budget|left|NaN/);
  });

  it("edited state offers Reset all", async () => {
    const onResetAll = vi.fn();
    const { rerender } = render(<OfferTotals totals={base} edited={false} onResetAll={onResetAll} />);
    expect(screen.queryByText("Edited · not saved")).toBeNull();
    expect(screen.queryByRole("button", { name: "Reset all" })).toBeNull();
    rerender(<OfferTotals totals={base} edited onResetAll={onResetAll} />);
    expect(screen.getByText("Edited · not saved")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reset all" }));
    expect(onResetAll).toHaveBeenCalledOnce();
  });

  it("announces the total", () => {
    render(<OfferTotals totals={base} edited={false} onResetAll={vi.fn()} />);
    expect(screen.getByText("€31,900.00").closest('[aria-live="polite"]')).not.toBeNull();
  });

  it("names the tier it totals", () => {
    render(<OfferTotals totals={base} edited={false} onResetAll={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Tier 1 total" })).toBeInTheDocument();
  });

  it("on Tier 2 shows the budget but no left or over line", () => {
    render(
      <OfferTotals
        totals={{ ...base, tier: 2, totalCents: 6_690_000, remainingCents: -2_690_000 }}
        edited={false}
        onResetAll={vi.fn()}
      />,
    );
    expect(screen.getByRole("heading", { name: "Tier 2 total" })).toBeInTheDocument();
    expect(screen.getByText("€66,900.00")).toBeInTheDocument();
    expect(screen.getByText("of €40,000.00 budget")).toBeInTheDocument();
    expect(screen.queryByText(/over budget|left$/)).toBeNull();
  });
});
