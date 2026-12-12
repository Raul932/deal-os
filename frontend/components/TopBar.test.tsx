import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

import { TopBar } from "./TopBar";

const ORGS = [{ id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" }];

describe("TopBar", () => {
  it("shows the organization name", () => {
    render(<TopBar orgs={ORGS} currentOrgId="1" />);
    expect(screen.getByText("Global Records Group")).toBeInTheDocument();
  });

  it("says when no organization is selected", () => {
    render(<TopBar orgs={[]} currentOrgId={null} />);
    expect(screen.getByText("No organization")).toBeInTheDocument();
  });

  it("calls onAnalyzeUrl when the Live URL Analyzer button is clicked", async () => {
    const onAnalyzeUrl = vi.fn();
    render(<TopBar orgs={[]} currentOrgId={null} onAnalyzeUrl={onAnalyzeUrl} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Live URL Analyzer" }),
    );
    expect(onAnalyzeUrl).toHaveBeenCalledTimes(1);
  });
});
