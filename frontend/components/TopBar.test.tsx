import { render, screen, waitFor, within } from "@testing-library/react";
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

  it("opens the Live URL Analyzer drawer", async () => {
    render(<TopBar orgs={[]} currentOrgId={null} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    const dialog = await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    expect(within(dialog).getByRole("textbox", { name: "Video link" })).toBeInTheDocument();
  });

  it("closes on Escape and the button opens it again", async () => {
    render(<TopBar orgs={[]} currentOrgId={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    expect(await screen.findByRole("dialog", { name: "Live URL Analyzer" })).toBeInTheDocument();
  });
});
