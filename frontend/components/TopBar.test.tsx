import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
let pathname = "/";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
  usePathname: () => pathname,
}));

import { TopBar } from "./TopBar";

const ORGS = [{ id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" }];

describe("TopBar", () => {
  beforeEach(() => {
    pathname = "/";
  });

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

  it("closes the drawer and drops its state when the organization changes", async () => {
    const { rerender } = render(<TopBar orgs={ORGS} currentOrgId="1" />);
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    const field = await screen.findByRole("textbox", { name: "Video link" });
    await userEvent.type(field, "https://youtu.be/abc");
    rerender(<TopBar orgs={ORGS} currentOrgId="2" />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    expect(await screen.findByRole("textbox", { name: "Video link" })).toHaveValue("");
  });

  it("closes the drawer when the page changes", async () => {
    const { rerender } = render(<TopBar orgs={ORGS} currentOrgId="1" />);
    await userEvent.click(screen.getByRole("button", { name: "Live URL Analyzer" }));
    await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    pathname = "/creators";
    rerender(<TopBar orgs={ORGS} currentOrgId="1" />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("has no drawer and a disabled button as the Suspense fallback", () => {
    render(<TopBar orgs={[]} currentOrgId={null} analyzerDisabled />);
    expect(screen.getByRole("button", { name: "Live URL Analyzer" })).toBeDisabled();
  });
});
