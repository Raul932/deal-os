import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/production/ProductionResults", () => ({
  ProductionResults: () => null,
}));

import Page from "@/app/(console)/script-to-sponsors/page";

describe("Script-to-Sponsors page", () => {
  it("labels the screen as mock data", () => {
    render(<Page />);
    expect(screen.getByRole("heading", { name: "Script-to-Sponsors" })).toBeInTheDocument();
    expect(screen.getByText("Mock data")).toBeInTheDocument();
  });
});
