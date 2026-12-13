import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/radar/RadarFeed", () => ({
  RadarFeed: ({ campaign }: { campaign?: number }) => (
    <p>{campaign === undefined ? "campaigns feed" : `campaigns feed: ${campaign}`}</p>
  ),
}));
vi.mock("@/components/radar/CooldownList", () => ({ CooldownList: () => <p>cooldown list</p> }));
vi.mock("@/components/radar/AdsWall", () => ({
  AdsWall: ({ filter }: { filter: { platform: string; category: string } }) => (
    <p>{`ads wall: ${filter.platform} ${filter.category}`}</p>
  ),
}));
vi.mock("@/components/radar/FutureStars", () => ({
  FutureStars: ({ filter }: { filter: string }) => <p>{`future stars: ${filter}`}</p>,
}));

import { RadarTabs } from "./RadarTabs";

async function renderTabs(params: Record<string, string | string[] | undefined>) {
  render(await RadarTabs({ searchParams: Promise.resolve(params) }));
}

describe("RadarTabs", () => {
  it("opens on Campaigns", async () => {
    await renderTabs({});
    expect(screen.getByText("campaigns feed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Campaigns" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Future Stars" })).toHaveAttribute(
      "href",
      "/radar?tab=future-stars",
    );
  });

  it("shows Future Stars on ?tab=future-stars", async () => {
    await renderTabs({ tab: "future-stars" });
    expect(screen.getByText("future stars: all")).toBeInTheDocument();
    expect(screen.queryByText("campaigns feed")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Future Stars" })).toHaveAttribute("aria-current", "page");
  });

  it("shows the cooldowns on ?tab=cooldowns (#37)", async () => {
    await renderTabs({ tab: "cooldowns" });
    expect(screen.getByText("cooldown list")).toBeInTheDocument();
    expect(screen.queryByText("campaigns feed")).not.toBeInTheDocument();
    const tab = screen.getByRole("link", { name: "Cooldowns" });
    expect(tab).toHaveAttribute("aria-current", "page");
    expect(tab).toHaveAttribute("href", "/radar?tab=cooldowns");
    expect(screen.getByRole("link", { name: "Campaigns" })).not.toHaveAttribute("aria-current");
  });

  it("passes the shortlisted filter and ignores unknown values", async () => {
    await renderTabs({ tab: "future-stars", filter: "shortlisted" });
    expect(screen.getByText("future stars: shortlisted")).toBeInTheDocument();
  });

  it("passes the confirmed filter", async () => {
    await renderTabs({ tab: "future-stars", filter: "confirmed" });
    expect(screen.getByText("future stars: confirmed")).toBeInTheDocument();
  });

  it("falls back to All on an unknown filter", async () => {
    await renderTabs({ tab: "future-stars", filter: "nope" });
    expect(screen.getByText("future stars: all")).toBeInTheDocument();
  });

  it("falls back to Campaigns and All on unknown values", async () => {
    await renderTabs({ tab: ["x", "y"], filter: "nope" });
    expect(screen.getByText("campaigns feed")).toBeInTheDocument();
  });

  it("shows the Ads this week wall on ?tab=ads with its filters", async () => {
    await renderTabs({ tab: "ads", platform: "tiktok", category: "beauty" });
    expect(screen.getByText("ads wall: tiktok beauty")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Ads this week" });
    expect(link).toHaveAttribute("href", "/radar?tab=ads");
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("drops odd wall filters to all", async () => {
    await renderTabs({ tab: "ads", platform: ["a", "b"], category: "x y" });
    expect(screen.getByText("ads wall: all all")).toBeInTheDocument();
  });

  it("passes a valid ?campaign= to the feed and ignores others", async () => {
    await renderTabs({ campaign: "7" });
    expect(screen.getByText("campaigns feed: 7")).toBeInTheDocument();
  });

  it.each(["0", "-1", "abc", "1.5"])("ignores ?campaign=%s", async (value) => {
    await renderTabs({ campaign: value });
    expect(screen.getByText("campaigns feed")).toBeInTheDocument();
  });
});
