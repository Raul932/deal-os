import { describe, expect, it } from "vitest";

import {
  agencies,
  creatorsHref,
  filterCreators,
  filterNotes,
  filtersToQuery,
  hasFilters,
  NO_FILTERS,
  parseFilters,
  sortCreators,
  type CreatorFilters,
} from "./creator-filters";
import type { CreatorSummary } from "./creators";

function creator(id: number, name: string, extra: Partial<CreatorSummary> = {}): CreatorSummary {
  return {
    id,
    name,
    is_roster: true,
    handles: {},
    median_views_10: 100_000,
    comments_to_views: 0.01,
    index_status: "ready",
    paid_exposures_count: 0,
    active_cooldowns_count: 0,
    is_premium: false,
    refused_categories: [],
    category_factors: {},
    platforms: ["youtube"],
    price_tier: "mid",
    top_age_band: "18-24",
    ...extra,
  };
}

const STEFAN = creator(1, "Ștefan Radu", {
  entity_id: 7,
  entity_name: "Global Records",
  platforms: ["youtube", "tiktok"],
  price_tier: "top",
  median_views_10: 900_000,
  comments_to_views: 0.02,
});
const STEFANIA = creator(2, "ȘTEFANIA", {
  is_roster: false,
  platforms: ["instagram"],
  price_tier: "micro",
  median_views_10: 20_000,
  comments_to_views: 0.05,
  top_age_band: "13-17",
});
const ANDA = creator(3, "Anda", {
  entity_id: 9,
  entity_name: "Cat Music",
  platforms: ["tiktok"],
  active_cooldowns_count: 2,
  top_age_band: "25-34",
});
const MARA = creator(4, "Mara", {
  entity_id: 7,
  entity_name: "Global Records",
  is_roster: false,
  active_cooldowns_count: 1,
  median_views_10: null,
  comments_to_views: null,
  price_tier: null,
  top_age_band: null,
});
const ALL = [STEFAN, STEFANIA, ANDA, MARA];

const names = (list: CreatorSummary[]) => list.map((c) => c.name);
const only = (f: Partial<CreatorFilters>) => names(filterCreators(ALL, { ...NO_FILTERS, ...f }));

describe("filterCreators", () => {
  it("searches part of a name, case and Romanian diacritics ignored", () => {
    expect(only({ q: "stefan" })).toEqual(["Ștefan Radu", "ȘTEFANIA"]);
    expect(only({ q: "  RADU " })).toEqual(["Ștefan Radu"]);
    expect(only({ q: "ştefania" })).toEqual(["ȘTEFANIA"]); // the old cedilla form too
    expect(only({ q: "zzz" })).toEqual([]);
  });

  it("filters by each field alone", () => {
    expect(only({ platform: "tiktok" })).toEqual(["Ștefan Radu", "Anda"]);
    expect(only({ agency: 7 })).toEqual(["Ștefan Radu", "Mara"]);
    expect(only({ list: "roster" })).toEqual(["Ștefan Radu", "Anda"]);
    expect(only({ list: "watchlist" })).toEqual(["ȘTEFANIA", "Mara"]);
    expect(only({ tier: "micro" })).toEqual(["ȘTEFANIA"]);
    expect(only({ age: "25-34" })).toEqual(["Anda"]);
    expect(only({ cooldown: true })).toEqual(["Anda", "Mara"]);
    expect(only({})).toEqual(names(ALL));
  });

  it("combines filters: roster with an active cooldown", () => {
    expect(only({ list: "roster", cooldown: true })).toEqual(["Anda"]);
    expect(only({ list: "watchlist", cooldown: true, agency: 7 })).toEqual(["Mara"]);
    expect(only({ platform: "instagram", list: "roster" })).toEqual([]);
  });
});

describe("the URL", () => {
  const full: CreatorFilters = {
    q: "ștefan radu",
    platform: "tiktok",
    agency: 7,
    list: "roster",
    tier: "top",
    age: "35+",
    cooldown: true,
    sort: "engagement",
  };

  it("writes only the set keys, in a fixed order", () => {
    expect(filtersToQuery(NO_FILTERS)).toBe("");
    expect(filtersToQuery({ ...NO_FILTERS, sort: "views", list: "roster", cooldown: true })).toBe(
      "list=roster&cooldown=1&sort=views",
    );
    expect(filtersToQuery(full)).toBe(
      "q=%C8%99tefan+radu&platform=tiktok&agency=7&list=roster&tier=top&age=35%2B&cooldown=1&sort=engagement",
    );
    expect(creatorsHref(NO_FILTERS)).toBe("/creators");
    expect(creatorsHref({ ...NO_FILTERS, tier: "mid" })).toBe("/creators?tier=mid");
  });

  it("reads back what it wrote", () => {
    for (const f of [NO_FILTERS, full, { ...NO_FILTERS, age: "13-17" as const, agency: 12 }]) {
      const params = Object.fromEntries(new URLSearchParams(filtersToQuery(f)));
      expect(parseFilters(params)).toEqual(f);
    }
  });

  it("ignores unknown values", () => {
    expect(
      parseFilters({
        tier: "huge",
        platform: "myspace",
        agency: "0",
        list: "all",
        age: "40-50",
        cooldown: "yes",
        sort: "price",
      }),
    ).toEqual(NO_FILTERS);
    expect(parseFilters({ agency: "abc" }).agency).toBeNull();
    expect(parseFilters({ tier: ["mid", "top"], q: ["anda", "x"] })).toEqual({ ...NO_FILTERS, tier: "mid", q: "anda" });
  });

  it("counts a filter but not the sort", () => {
    expect(hasFilters(NO_FILTERS)).toBe(false);
    expect(hasFilters({ ...NO_FILTERS, sort: "views" })).toBe(false);
    expect(hasFilters({ ...NO_FILTERS, q: "   " })).toBe(false);
    expect(hasFilters({ ...NO_FILTERS, q: "a" })).toBe(true);
    expect(hasFilters({ ...NO_FILTERS, cooldown: true })).toBe(true);
    expect(hasFilters({ ...NO_FILTERS, agency: 3 })).toBe(true);
  });
});

describe("sortCreators", () => {
  it("puts the most viewed first and creators without views last", () => {
    expect(names(sortCreators(ALL, "views"))).toEqual(["Ștefan Radu", "Anda", "ȘTEFANIA", "Mara"]);
  });

  it("sorts by engagement, highest first", () => {
    expect(names(sortCreators(ALL, "engagement"))).toEqual(["ȘTEFANIA", "Ștefan Radu", "Anda", "Mara"]);
  });

  it("orders equal figures by name and keeps the order with no sort", () => {
    const b = creator(10, "Bianca");
    const a = creator(11, "Alina");
    expect(names(sortCreators([b, a], "views"))).toEqual(["Alina", "Bianca"]);
    expect(names(sortCreators([b, a], null))).toEqual(["Bianca", "Alina"]);
    const input = [b, a];
    sortCreators(input, "views");
    expect(names(input)).toEqual(["Bianca", "Alina"]); // never sorts in place
  });
});

describe("agencies", () => {
  it("lists each agency once, by name", () => {
    expect(agencies(ALL)).toEqual([
      { id: 9, name: "Cat Music" },
      { id: 7, name: "Global Records" },
    ]);
    expect(agencies([STEFANIA])).toEqual([]);
  });
});

describe("filterNotes", () => {
  const EST = { source: "estimated", age_band_shares: {}, country_shares: {}, language_mix: {} } as const;
  const noTier = creator(5, "Nou", { price_tier: null, median_views_10: null });
  const guessed = creator(6, "Ghicit", { top_age_band: "18-24", audience: EST });
  const all = [...ALL, noTier, guessed];

  it("is all zero while tier and audience are off", () => {
    expect(filterNotes(all, NO_FILTERS)).toEqual({ noTier: 0, noAge: 0, estimated: 0 });
  });

  it("counts the creators a set tier drops for having none, among the other filters' matches", () => {
    expect(filterNotes(all, { ...NO_FILTERS, tier: "mid" }).noTier).toBe(2);
    expect(filterNotes(all, { ...NO_FILTERS, tier: "mid", list: "roster" }).noTier).toBe(1);
  });

  it("counts the creators a set age drops for having no band, and the estimated matches", () => {
    const notes = filterNotes(all, { ...NO_FILTERS, age: "18-24" });
    expect(notes.noAge).toBe(1);
    expect(notes.estimated).toBe(1);
    expect(filterNotes(all, { ...NO_FILTERS, tier: "mid" }).estimated).toBe(0);
  });
});
