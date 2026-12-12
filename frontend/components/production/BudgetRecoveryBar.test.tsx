import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BudgetRecoveryBar } from "./BudgetRecoveryBar";

describe("BudgetRecoveryBar", () => {
  it("states the budget, the covered amount and the slot count", () => {
    render(<BudgetRecoveryBar budgetEur={250000} coveredValuesEur={[15000, 15000, 30000]} />);
    expect(
      screen.getByText("Budget €250,000 → €60,000 covered by 3 approved slots (24%)"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Budget covered" })).toHaveAttribute(
      "aria-valuenow",
      "24",
    );
  });

  it("shows the real percent past 100 but never overfills the bar", () => {
    render(<BudgetRecoveryBar budgetEur={250000} coveredValuesEur={[300000]} />);
    expect(screen.getByText(/\(120%\)$/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  });
});
