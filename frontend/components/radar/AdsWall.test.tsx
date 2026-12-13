import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import mock from "../../../contracts/mocks/ads_this_week.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

import { AdsWall } from "./AdsWall";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = { error: { detail: "boom" }, response: { ok: false, status: 500 } };
const ALL = { platform: "all", category: "all" };

async function renderWall(data: unknown = ok(mock), filter = ALL) {
  get.mockResolvedValue(data);
  render(await AdsWall({ filter }));
}

function stat(label: string): string {
  return screen.getByText(label, { selector: "dt" }).nextElementSibling!.textContent!;
}

describe("AdsWall", () => {
  beforeEach(() => get.mockReset());

  it("reads the wall endpoint", async () => {
    await renderWall();
    expect(get).toHaveBeenCalledWith("/api/radar/ads-this-week");
  });

  it("shows the four counts", async () => {
    await renderWall();
    expect(stat("Ads this week")).toBe("3");
    expect(stat("Brands")).toBe("2");
    expect(stat("Creators")).toBe("2");
    expect(stat("Brands with a contact")).toBe("1");
  });

  it("lists the items in the order received, with screenshot, creator, brand and label", async () => {
    await renderWall();
    const list = screen.getByRole("list", { name: "Paid posts and stories, newest first" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Lumina Cosmetics (mock)");
    expect(items[0]).toHaveTextContent("Ioana Pop (mock)");
    expect(items[0]).toHaveTextContent("Paid story");
    expect(items[1]).toHaveTextContent("Rapid Phones (mock)");
    expect(items[1]).toHaveTextContent("Paid post");
    const img = within(items[0]).getByRole("img", {
      name: "Screenshot: Ioana Pop (mock)'s paid story for Lumina Cosmetics (mock)",
    });
    expect(img).toHaveAttribute("src", mock[0].exposure.evidence_frame_url);
    expect(items[2]).toHaveTextContent("No screenshot");
    expect(within(items[0]).getByRole("heading", { level: 2 })).toHaveTextContent(
      "Lumina Cosmetics (mock)",
    );
  });

  it("opens the item's campaign; an item without one is not a link", async () => {
    await renderWall();
    const link = screen.getByRole("link", { name: /^Lumina Cosmetics \(mock\): paid story by/ });
    expect(link).toHaveAttribute("href", "/radar?campaign=7");
    expect(link).toHaveAccessibleName(
      "Lumina Cosmetics (mock): paid story by Ioana Pop (mock) on Instagram, 12 Dec 2026. Open the campaign.",
    );
    expect(screen.getByRole("link", { name: /^Rapid Phones/ })).toHaveAttribute(
      "href",
      "/radar?campaign=8",
    );
    expect(screen.queryByRole("link", { name: /^lumina cosmetics/ })).not.toBeInTheDocument();
    expect(screen.getByText("Not in a campaign yet: run a scan.")).toBeInTheDocument();
  });

  it("every filter chip and card link has a 44 px target class", async () => {
    await renderWall();
    for (const nav of screen.getAllByRole("navigation")) {
      for (const link of within(nav).getAllByRole("link")) {
        expect(link.className).toMatch(/min-h-11/);
        expect(link.className).toMatch(/min-w-11/);
      }
    }
  });

  it("filter chips keep the other filter and mark the active one", async () => {
    await renderWall(ok(mock), { platform: "instagram", category: "all" });
    const platform = screen.getByRole("navigation", { name: "Filter by platform" });
    expect(within(platform).getByRole("link", { name: "Instagram" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(platform).getByRole("link", { name: "TikTok" })).toHaveAttribute(
      "href",
      "/radar?tab=ads&platform=tiktok",
    );
    const category = screen.getByRole("navigation", { name: "Filter by category" });
    expect(within(category).getByRole("link", { name: "Beauty" })).toHaveAttribute(
      "href",
      "/radar?tab=ads&platform=instagram&category=beauty",
    );
    expect(within(category).getByRole("link", { name: "All" })).toHaveAttribute("aria-current", "page");
    expect(stat("Ads this week")).toBe("2");
    expect(screen.queryByText("Rapid Phones (mock)")).not.toBeInTheDocument();
  });

  it("says when nothing matches the filter, with a way to clear it", async () => {
    await renderWall(ok(mock), { platform: "tiktok", category: "beauty" });
    expect(screen.getByText("Nothing matches this filter.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Clear the filters" })).toHaveAttribute(
      "href",
      "/radar?tab=ads",
    );
    expect(stat("Ads this week")).toBe("0");
  });

  it("shows the empty state and the load error", async () => {
    await renderWall(ok([]));
    expect(
      screen.getByText("No paid posts or stories from outside creators in the last 7 days."),
    ).toBeInTheDocument();
    get.mockReset();
    await renderWall(fail);
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
