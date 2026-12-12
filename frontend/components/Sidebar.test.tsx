import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WORKSPACES } from "@/lib/workspaces";
import { Sidebar } from "./Sidebar";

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
});
