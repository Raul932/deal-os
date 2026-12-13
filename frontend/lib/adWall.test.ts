import { describe, expect, it } from "vitest";
import mock from "../../contracts/mocks/ads_this_week.json";
import {
  adLabel,
  campaignHref,
  categoryLabel,
  filterWall,
  parseWallParams,
  wallCounts,
  wallFilters,
  wallHref,
  type AdWallItem,
} from "./adWall";

const items = mock as AdWallItem[];
const ALL = { platform: "all", category: "all" };

describe("parseWallParams", () => {
  it("reads the platform and category", () => {
    expect(parseWallParams({ platform: "tiktok", category: "household_care" })).toEqual({
      platform: "tiktok",
      category: "household_care",
    });
  });

  it("falls back to all on missing, repeated or odd values", () => {
    expect(parseWallParams({})).toEqual(ALL);
    expect(parseWallParams({ platform: ["a", "b"], category: "Beauty<script>" })).toEqual(ALL);
  });
});

describe("filterWall", () => {
  it("keeps everything on all", () => {
    expect(filterWall(items, ALL)).toEqual(items);
  });

  it("filters by platform, by category and by both", () => {
    const ids = (f: typeof ALL) => filterWall(items, f).map((i) => i.exposure.id);
    expect(ids({ platform: "tiktok", category: "all" })).toEqual([40]);
    expect(ids({ platform: "all", category: "beauty" })).toEqual([41, 39]);
    expect(ids({ platform: "tiktok", category: "beauty" })).toEqual([]);
  });
});

describe("wallCounts", () => {
  it("counts ads, case-folded brands, creators and brands with a contact", () => {
    expect(wallCounts(items)).toEqual({ ads: 3, brands: 2, creators: 2, brandsWithContact: 1 });
  });

  it("counts the filtered list", () => {
    const tiktok = filterWall(items, { platform: "tiktok", category: "all" });
    expect(wallCounts(tiktok)).toEqual({ ads: 1, brands: 1, creators: 1, brandsWithContact: 0 });
    expect(wallCounts([])).toEqual({ ads: 0, brands: 0, creators: 0, brandsWithContact: 0 });
  });
});

describe("wallFilters", () => {
  it("lists the platforms and categories present, sorted, once each", () => {
    expect(wallFilters(items)).toEqual({
      platforms: ["instagram", "tiktok"],
      categories: ["beauty", "smartphones"],
    });
  });
});

describe("links and labels", () => {
  it("builds the wall URL without all values", () => {
    expect(wallHref(ALL)).toBe("/radar?tab=ads");
    expect(wallHref({ platform: "tiktok", category: "beauty" })).toBe(
      "/radar?tab=ads&platform=tiktok&category=beauty",
    );
  });

  it("links to the campaign on the Campaigns tab", () => {
    expect(campaignHref(7)).toBe("/radar?campaign=7");
  });

  it("labels a story and a post", () => {
    expect(items.map(adLabel)).toEqual(["Paid story", "Paid post", "Paid post"]);
  });

  it("labels a category", () => {
    expect(categoryLabel("household_care")).toBe("Household care");
  });
});
