/**
 * The creators page's search, filters and sort (#131 Part D). The state lives in the URL, so
 * a reload or a shared link shows the same list. No React here: every rule is unit-tested.
 */
import { foldName, type AgeBand } from "./brief-form";
import type { CreatorSummary } from "./creators";

export type Platform = CreatorSummary["platforms"][number];
export type PriceTier = NonNullable<CreatorSummary["price_tier"]>;
export type CreatorListName = "roster" | "watchlist";
export type CreatorSort = "views" | "engagement";

export interface CreatorFilters {
  q: string;
  platform: Platform | null;
  agency: number | null;
  list: CreatorListName | null;
  tier: PriceTier | null;
  age: AgeBand | null;
  cooldown: boolean;
  sort: CreatorSort | null;
}

export interface Agency {
  id: number;
  name: string;
}

export const NO_FILTERS: CreatorFilters = {
  q: "",
  platform: null,
  agency: null,
  list: null,
  tier: null,
  age: null,
  cooldown: false,
  sort: null,
};

export const PLATFORMS: readonly Platform[] = ["youtube", "tiktok", "instagram"];
export const PLATFORM_NAME: Record<Platform, string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

export const LISTS: readonly CreatorListName[] = ["roster", "watchlist"];
export const LIST_NAME: Record<CreatorListName, string> = { roster: "Roster", watchlist: "Market creators" };

export const PRICE_TIERS: readonly PriceTier[] = ["micro", "mid", "top"];
export const TIER_NAME: Record<PriceTier, string> = { micro: "Micro", mid: "Mid", top: "Top" };

export const FILTER_AGE_BANDS: readonly AgeBand[] = ["13-17", "18-24", "25-34", "35+"];

export const SORTS: readonly CreatorSort[] = ["views", "engagement"];
export const SORT_NAME: Record<CreatorSort, string> = {
  views: "Median views",
  engagement: "Engagement",
};

type Params = Record<string, string | string[] | undefined>;

/** A key given once or more: its first value; undefined when missing. */
function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function oneOf<T extends string>(values: readonly T[], raw: string | undefined): T | null {
  return raw !== undefined && (values as readonly string[]).includes(raw) ? (raw as T) : null;
}

/** The filters in the URL's search params. A missing or unknown value is no filter. */
export function parseFilters(params: Params): CreatorFilters {
  const agency = first(params.agency);
  return {
    q: (first(params.q) ?? "").trim(),
    platform: oneOf(PLATFORMS, first(params.platform)),
    agency: agency !== undefined && /^[1-9]\d*$/.test(agency) ? Number(agency) : null,
    list: oneOf(LISTS, first(params.list)),
    tier: oneOf(PRICE_TIERS, first(params.tier)),
    age: oneOf(FILTER_AGE_BANDS, first(params.age)),
    cooldown: first(params.cooldown) === "1",
    sort: oneOf(SORTS, first(params.sort)),
  };
}

/** The search string for `/creators?…`, without the `?`: only the set keys, in a fixed order. */
export function filtersToQuery(f: CreatorFilters): string {
  const query = new URLSearchParams();
  const q = f.q.trim();
  if (q) query.set("q", q);
  if (f.platform) query.set("platform", f.platform);
  if (f.agency !== null) query.set("agency", String(f.agency));
  if (f.list) query.set("list", f.list);
  if (f.tier) query.set("tier", f.tier);
  if (f.age) query.set("age", f.age);
  if (f.cooldown) query.set("cooldown", "1");
  if (f.sort) query.set("sort", f.sort);
  return query.toString();
}

/** The page's URL for these filters: `/creators` when none is set. */
export function creatorsHref(f: CreatorFilters): string {
  const query = filtersToQuery(f);
  return query ? `/creators?${query}` : "/creators";
}

/** Whether a filter narrows the list (the sort only orders it). */
export function hasFilters(f: CreatorFilters): boolean {
  return (
    f.q.trim() !== "" ||
    f.platform !== null ||
    f.agency !== null ||
    f.list !== null ||
    f.tier !== null ||
    f.age !== null ||
    f.cooldown
  );
}

/**
 * The creators every set filter lets through, in the given order. The search matches part of
 * the name, case and diacritics ignored ("stefan" finds "Ștefan Radu").
 */
export function filterCreators(creators: readonly CreatorSummary[], f: CreatorFilters): CreatorSummary[] {
  const q = foldName(f.q);
  return creators.filter(
    (c) =>
      (q === "" || foldName(c.name).includes(q)) &&
      (f.platform === null || c.platforms.includes(f.platform)) &&
      (f.agency === null || c.entity_id === f.agency) &&
      (f.list === null || c.is_roster === (f.list === "roster")) &&
      (f.tier === null || c.price_tier === f.tier) &&
      (f.age === null || c.top_age_band === f.age) &&
      (!f.cooldown || c.active_cooldowns_count > 0),
  );
}

/** What the tier and audience filters leave out or guess at. */
export type FilterNotes = {
  /** Creators the other filters let through that have no tier (no views yet). */
  noTier: number;
  /** Creators the other filters let through that have no age band (no audience). */
  noAge: number;
  /** Listed creators whose age band comes from an estimated audience, not a verified one. */
  estimated: number;
};

export const NO_NOTES: FilterNotes = { noTier: 0, noAge: 0, estimated: 0 };

/**
 * Counts for the notes under the toolbar: creators the tier or audience filter drops because
 * the field is unknown, and listed ones whose audience is only estimated. All zero while the
 * tier and audience filters are off.
 */
export function filterNotes(creators: readonly CreatorSummary[], f: CreatorFilters): FilterNotes {
  const rest = filterCreators(creators, { ...f, tier: null, age: null });
  return {
    noTier: f.tier === null ? 0 : rest.filter((c) => c.price_tier == null).length,
    noAge: f.age === null ? 0 : rest.filter((c) => c.top_age_band == null).length,
    estimated:
      f.age === null
        ? 0
        : filterCreators(creators, f).filter((c) => c.audience?.source === "estimated").length,
  };
}

function sortValue(c: CreatorSummary, sort: CreatorSort): number | null {
  const value = sort === "views" ? c.median_views_10 : c.comments_to_views;
  return value ?? null;
}

function byName(a: CreatorSummary, b: CreatorSummary): number {
  return a.name.localeCompare(b.name, "ro", { sensitivity: "base" }) || a.id - b.id;
}

/**
 * The creators by median views or engagement, highest first; a creator without the figure
 * goes last; equal figures by name. No sort keeps the given order (the backend's: roster
 * first, then by name).
 */
export function sortCreators(creators: readonly CreatorSummary[], sort: CreatorSort | null): CreatorSummary[] {
  if (sort === null) return [...creators];
  return [...creators].sort((a, b) => {
    const x = sortValue(a, sort);
    const y = sortValue(b, sort);
    if (x === null || y === null) {
      if (x !== y) return x === null ? 1 : -1;
      return byName(a, b);
    }
    return y - x || byName(a, b);
  });
}

/** The agencies (own brands) the creators belong to, once each, by name. */
export function agencies(creators: readonly CreatorSummary[]): Agency[] {
  const byId = new Map<number, string>();
  for (const c of creators) {
    if (c.entity_id == null || byId.has(c.entity_id)) continue;
    byId.set(c.entity_id, c.entity_name ?? `Agency ${c.entity_id}`);
  }
  return [...byId]
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name, "ro", { sensitivity: "base" }) || a.id - b.id);
}
