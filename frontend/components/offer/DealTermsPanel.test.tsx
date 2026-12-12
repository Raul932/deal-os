import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { NO_TERMS, type DealTerms, type TermOptions } from "@/lib/deal-terms";
import { DealTermsPanel } from "./DealTermsPanel";

const OPTIONS: TermOptions = { exclusivity: { "3_months": 1.3, "6_months": 1.5 }, usage_rights: 1.3, peak_season: 1.2 };

function panel(terms: DealTerms = NO_TERMS, disabled = false) {
  const onChange = vi.fn();
  render(<DealTermsPanel terms={terms} options={OPTIONS} onChange={onChange} disabled={disabled} />);
  return { onChange };
}

describe("DealTermsPanel", () => {
  it("shows exclusivity as three pressed-state buttons with their factors", () => {
    panel();
    const group = within(screen.getByRole("group", { name: "Exclusivity" }));
    expect(group.getByRole("button", { name: "None" })).toHaveAttribute("aria-pressed", "true");
    expect(group.getByRole("button", { name: "3 months × 1.3" })).toHaveAttribute("aria-pressed", "false");
    expect(group.getByRole("button", { name: "6 months × 1.5" })).toHaveAttribute("aria-pressed", "false");
    expect(
      screen.getByText("Each term multiplies every creator's price. Slots, events and tracks are not surcharged."),
    ).toBeInTheDocument();
  });

  it("reports the terms each control sets", async () => {
    const { onChange } = panel();
    await userEvent.click(screen.getByRole("button", { name: "3 months × 1.3" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_TERMS, exclusivity: "3_months" });
    await userEvent.click(screen.getByRole("checkbox", { name: /paid ads/ }));
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_TERMS, usage_rights: true });
    await userEvent.click(screen.getByRole("checkbox", { name: /runs in Q4/ }));
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_TERMS, peak_season: true });
  });

  it("shows the set terms and their factors", () => {
    panel({ exclusivity: "6_months", usage_rights: true, peak_season: false });
    expect(screen.getByRole("button", { name: "6 months × 1.5" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("checkbox", { name: /paid ads/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /runs in Q4/ })).not.toBeChecked();
    expect(screen.getByText("Usage rights × 1.3")).toBeInTheDocument();
    expect(screen.getByText("Peak season × 1.2")).toBeInTheDocument();
  });

  it("changes nothing when disabled", async () => {
    const { onChange } = panel(NO_TERMS, true);
    expect(screen.getByRole("button", { name: "3 months × 1.3" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /paid ads/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: /runs in Q4/ }));
    expect(onChange).not.toHaveBeenCalled();
  });
});
