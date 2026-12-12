import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { TopBar } from "./TopBar";

describe("TopBar", () => {
  it("shows the organization name", () => {
    render(<TopBar orgName="Global Records Group" />);
    expect(screen.getByText("Global Records Group")).toBeInTheDocument();
  });

  it("says when no organization is selected", () => {
    render(<TopBar orgName={null} />);
    expect(screen.getByText("No organization")).toBeInTheDocument();
  });

  it("calls onAnalyzeUrl when the Live URL Analyzer button is clicked", async () => {
    const onAnalyzeUrl = vi.fn();
    render(<TopBar orgName={null} onAnalyzeUrl={onAnalyzeUrl} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Live URL Analyzer" }),
    );
    expect(onAnalyzeUrl).toHaveBeenCalledTimes(1);
  });
});
