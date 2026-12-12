import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BudgetRecoveryBar } from "./BudgetRecoveryBar";

describe("BudgetRecoveryBar", () => {
  it("shows the backend's budget_recovery exactly, with no arithmetic", () => {
    render(
      <BudgetRecoveryBar
        recovery={{ budget_eur: 250000, covered_eur: 45000, approved_slots: 2, percent: 18 }}
      />,
    );
    expect(
      screen.getByText("Budget €250,000 → €45,000 covered by 2 approved slots (18%)"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Budget covered" })).toHaveAttribute(
      "aria-valuenow",
      "18",
    );
  });

  it("shows the real percent past 100 but never overfills the bar", () => {
    render(
      <BudgetRecoveryBar
        recovery={{ budget_eur: 250000, covered_eur: 300000, approved_slots: 1, percent: 120 }}
      />,
    );
    expect(screen.getByText(/\(120%\)$/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  });
});
