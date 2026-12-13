import type { components } from "./types";

/** One paid post or story of an outside creator on the "Ads this week" wall (#165). */
export type AdWallItem = components["schemas"]["AdWallItem"];

/** The wall's filters; `"all"` is no filter. */
export interface WallFilter {
  platform: string;
  category: string;
}

type SearchParams = Record<string, string | string[] | undefined>;

const KEY = /^[a-z0-9_]+$/;

function param(value: string | string[] | undefined): string {
  return typeof value === "string" && KEY.test(value) ? value : "all";
}

/** The filters in the URL; a missing, repeated or odd value is `"all"`. */
export function parseWallParams(params: SearchParams): WallFilter {
  return { platform: param(params.platform), category: param(params.category) };
}

export function filterWall(items: readonly AdWallItem[], f: WallFilter): AdWallItem[] {
  return items.filter(
    ({ exposure: e }) =>
      (f.platform === "all" || e.platform === f.platform) &&
      (f.category === "all" || e.category === f.category),
  );
}

export interface WallCounts {
  ads: number;
  brands: number;
  creators: number;
  brandsWithContact: number;
}

/** The counts at the top of the wall, for the items it shows. Brands are case-folded. */
export function wallCounts(items: readonly AdWallItem[]): WallCounts {
  const brands = new Set<string>();
  const withContact = new Set<string>();
  const creators = new Set<number>();
  for (const { exposure: e, brand_has_contact } of items) {
    const brand = e.brand.trim().toLowerCase();
    brands.add(brand);
    if (brand_has_contact) withContact.add(brand);
    creators.add(e.creator_id);
  }
  return {
    ads: items.length,
    brands: brands.size,
    creators: creators.size,
    brandsWithContact: withContact.size,
  };
}

/** The platforms and categories present this week, sorted, for the filter chips. */
export function wallFilters(items: readonly AdWallItem[]): {
  platforms: string[];
  categories: string[];
} {
  const sorted = (values: string[]) => [...new Set(values)].sort();
  return {
    platforms: sorted(items.map((i) => i.exposure.platform)),
    categories: sorted(items.map((i) => i.exposure.category)),
  };
}

/** The wall's URL for these filters; `"all"` is left out. */
export function wallHref(f: WallFilter): string {
  const q = new URLSearchParams({ tab: "ads" });
  if (f.platform !== "all") q.set("platform", f.platform);
  if (f.category !== "all") q.set("category", f.category);
  return `/radar?${q.toString()}`;
}

/** The Campaigns tab with this campaign's card focused. */
export function campaignHref(campaignId: number): string {
  return `/radar?campaign=${campaignId}`;
}

export function adLabel(item: AdWallItem): string {
  return item.exposure.is_story ? "Paid story" : "Paid post";
}

/** "household_care" → "Household care". */
export function categoryLabel(category: string): string {
  const text = category.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
