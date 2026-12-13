import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
let pathname = "/";
let analyzing = false;
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
  usePathname: () => pathname,
}));
vi.mock("@/lib/production-runs", () => ({
  useProductionRuns: () => ({ analyzing }),
}));

import { WORKSPACES } from "@/lib/workspaces";
import { SidebarFrame } from "./SidebarFrame";

const ORGS = [{ id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" }];

// The org name also shows (shortened) in the narrow header: read the desktop sidebar.
const sidebar = () => within(screen.getByRole("complementary"));
const analyzerButton = () => screen.getByRole("button", { name: "Live URL Analyzer" });

describe("SidebarFrame", () => {
  beforeEach(() => {
    pathname = "/";
    analyzing = false;
  });

  it("keeps 44px tap targets on the sidebar links, the switcher and the narrow header", () => {
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    const links = within(sidebar().getByRole("navigation", { name: "Workspaces" })).getAllByRole("link");
    for (const link of links) expect(link).toHaveClass("min-h-11");
    const header = within(screen.getByRole("banner"));
    for (const pill of header.getAllByRole("link")) expect(pill).toHaveClass("min-h-11");
    expect(header.getByRole("button", { name: "Open Live URL Analyzer" })).toHaveClass("size-11");
    expect(header.getByRole("button", { name: /Switch organization/ })).toHaveClass("min-h-11");
  });

  it("shows the running-script spinner on the narrow header's Script-to-Sponsors pill", () => {
    analyzing = true;
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    const pill = within(screen.getByRole("banner")).getByRole("link", { name: /Script-to-Sponsors/ });
    expect(within(pill).getByRole("img", { name: "A script is being analyzed" })).toBeInTheDocument();
    expect(within(screen.getByRole("banner")).getAllByRole("img", { name: "A script is being analyzed" })).toHaveLength(1);
  });

  it("shows no spinner in the narrow header when no script is analyzing", () => {
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    expect(within(screen.getByRole("banner")).queryByRole("img")).not.toBeInTheDocument();
  });

  it("shows the organization name", () => {
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    expect(sidebar().getByText("Global Records Group")).toBeInTheDocument();
  });

  it("says when no organization is selected", () => {
    render(<SidebarFrame orgs={[]} currentOrgId={null} />);
    expect(sidebar().getByText("No organization")).toBeInTheDocument();
  });

  it("holds a Workspaces label and the six workspace links", () => {
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    expect(sidebar().getByText("Workspaces")).toBeInTheDocument();
    const links = within(sidebar().getByRole("navigation", { name: "Workspaces" })).getAllByRole(
      "link",
    );
    expect(links).toHaveLength(6);
    expect(links.map((l) => l.getAttribute("href"))).toEqual(WORKSPACES.map((w) => w.href));
  });

  it("marks the current workspace in the sidebar and the narrow header", () => {
    pathname = "/vault";
    render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    const current = screen
      .getAllByRole("link")
      .filter((l) => l.getAttribute("aria-current") === "page");
    expect(current).toHaveLength(2);
    for (const link of current) expect(link).toHaveAttribute("href", "/vault");
  });

  it("opens the Live URL Analyzer drawer", async () => {
    render(<SidebarFrame orgs={[]} currentOrgId={null} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(analyzerButton());
    const dialog = await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    expect(within(dialog).getByRole("textbox", { name: "Video link" })).toBeInTheDocument();
  });

  it("opens the same single drawer from the narrow header's button", async () => {
    render(<SidebarFrame orgs={[]} currentOrgId={null} />);
    await userEvent.click(screen.getByRole("button", { name: "Open Live URL Analyzer" }));
    expect(await screen.findAllByRole("dialog", { name: "Live URL Analyzer" })).toHaveLength(1);
  });

  it("closes on Escape and the button opens it again", async () => {
    render(<SidebarFrame orgs={[]} currentOrgId={null} />);
    await userEvent.click(analyzerButton());
    await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await userEvent.click(analyzerButton());
    expect(await screen.findByRole("dialog", { name: "Live URL Analyzer" })).toBeInTheDocument();
  });

  it("closes the drawer and drops its state when the organization changes", async () => {
    const { rerender } = render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    await userEvent.click(analyzerButton());
    const field = await screen.findByRole("textbox", { name: "Video link" });
    await userEvent.type(field, "https://youtu.be/abc");
    rerender(<SidebarFrame orgs={ORGS} currentOrgId="2" />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(analyzerButton());
    expect(await screen.findByRole("textbox", { name: "Video link" })).toHaveValue("");
  });

  it("closes the drawer when the page changes", async () => {
    const { rerender } = render(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    await userEvent.click(analyzerButton());
    await screen.findByRole("dialog", { name: "Live URL Analyzer" });
    pathname = "/creators";
    rerender(<SidebarFrame orgs={ORGS} currentOrgId="1" />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("has no drawer, disabled Analyzer buttons and nothing current as the Suspense fallback", () => {
    render(<SidebarFrame orgs={[]} currentOrgId={null} pending />);
    expect(analyzerButton()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open Live URL Analyzer" })).toBeDisabled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getAllByRole("link").filter((l) => l.hasAttribute("aria-current"))).toHaveLength(0);
  });
});
