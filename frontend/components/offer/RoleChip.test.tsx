import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RoleChip } from "./RoleChip";

describe("RoleChip", () => {
  it("shows the stage's label", () => {
    render(<RoleChip role="consideration" />);
    const chip = screen.getByText("Consideration");
    expect(chip).toHaveAttribute("data-serves", "false");
    expect(chip.className).toContain("text-muted-foreground");
  });

  it("marks a line that serves the brief in the clean colour", () => {
    render(<RoleChip role="awareness" serves />);
    const chip = screen.getByText("Awareness · serves the brief");
    expect(chip).toHaveAttribute("data-serves", "true");
    expect(chip.className).toContain("text-severity-clean");
  });

  it("shows nothing for a line with no role", () => {
    const { container } = render(<RoleChip role={null} serves />);
    expect(container).toBeEmptyDOMElement();
  });
});
