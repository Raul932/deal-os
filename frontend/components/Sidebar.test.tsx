import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WORKSPACES } from "@/lib/workspaces";
import { Sidebar, SidebarNav } from "./Sidebar";

let mockPath = "/deal-room";
vi.mock("next/navigation", () => ({ usePathname: () => mockPath }));
let mockAnalyzing = false;
vi.mock("@/lib/production-runs", () => ({
  useProductionRuns: () => ({ analyzing: mockAnalyzing }),
}));

describe("Sidebar", () => {
  beforeEach(() => {
    mockPath = "/deal-room";
    mockAnalyzing = false;
  });

  it("links to the five workspaces in order", () => {
    render(<Sidebar />);
    const links = screen.getAllByRole("link");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(
      WORKSPACES.map((w) => w.href),
    );
    expect(links.map((l) => l.textContent)).toEqual(
      WORKSPACES.map((w) => w.label),
    );
  });

  it("marks only the workspace of a nested route as current", () => {
    mockPath = "/creators/abc";
    render(<Sidebar />);
    const current = screen
      .getAllByRole("link")
      .filter((l) => l.getAttribute("aria-current") === "page");
    expect(current).toHaveLength(1);
    expect(current[0]).toHaveTextContent("Creators");
  });

  it("renders the links with none current while the path streams in", () => {
    render(<SidebarNav current={null} />);
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(WORKSPACES.length);
    expect(links.filter((l) => l.hasAttribute("aria-current"))).toHaveLength(0);
  });

  it("shows a spinner on Script-to-Sponsors while a script analyzes", () => {
    mockAnalyzing = true;
    render(<Sidebar />);
    const spinner = screen.getByRole("img", { name: "A script is being analyzed" });
    expect(spinner.closest("a")).toHaveAttribute("href", "/script-to-sponsors");
    expect(screen.getAllByRole("img", { name: "A script is being analyzed" })).toHaveLength(1);
  });

  it("shows no spinner when nothing analyzes, nor in the fallback", () => {
    render(<Sidebar />);
    expect(screen.queryByRole("img", { name: "A script is being analyzed" })).toBeNull();
  });
});
