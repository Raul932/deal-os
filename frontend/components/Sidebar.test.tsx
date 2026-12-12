import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WORKSPACES } from "@/lib/workspaces";
import { Sidebar, SidebarNav } from "./Sidebar";

let mockPath = "/deal-room";
vi.mock("next/navigation", () => ({ usePathname: () => mockPath }));

describe("Sidebar", () => {
  beforeEach(() => {
    mockPath = "/deal-room";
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
});
