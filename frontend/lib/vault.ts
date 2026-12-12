/**
 * Rules of the Inventory Vault screen (`GET /api/vault/overview`): the filters, the grouping by
 * production and the lines that say who holds a slot. No React and no euro arithmetic here:
 * every count and value comes from the backend.
 */
import type { ApiError } from "./api";
import { brandKey, foldName } from "./brief-form";
import { categoryLabel } from "./creator-pricing";
import { LEVEL_LABEL } from "./production";
import type { components } from "./types";

export type VaultOverview = components["schemas"]["VaultOverview"];
export type VaultSlot = components["schemas"]["VaultSlot"];
export type DealRef = components["schemas"]["DealRef"];
export type SlotLevel = NonNullable<VaultSlot["integration_level"]>;

/** The three statuses a slot has while it is in the Vault. */
export type SlotState = "published" | "reserved" | "sold";
export const SLOT_STATES: readonly SlotState[] = ["published", "reserved", "sold"];

export const STATE_LABEL: Record<SlotState, string> = {
  published: "Available",
  reserved: "Reserved",
  sold: "Sold",
};

/** The slot's Vault status; the overview lists only these three, anything else reads as Available. */
export function slotState(slot: Pick<VaultSlot, "status">): SlotState {
  return (SLOT_STATES as readonly string[]).includes(slot.status) ? (slot.status as SlotState) : "published";
}

export type VaultLayout = "cards" | "list";
export const LAYOUT_KEY = "vault-view";

/** A stored layout; anything but "list" (missing, old or garbled) is the default, Cards. */
export function parseLayout(raw: string | null | undefined): VaultLayout {
  return raw === "list" ? "list" : "cards";
}

export interface VaultFilters {
  query: string;
  productionId: number | null;
  category: string | null;
  level: SlotLevel | null;
  state: SlotState | null;
}

export const NO_FILTERS: VaultFilters = {
  query: "",
  productionId: null,
  category: null,
  level: null,
  state: null,
};

export function isFiltered(f: VaultFilters): boolean {
  return (
    f.query.trim() !== "" || f.productionId !== null || f.category !== null || f.level !== null || f.state !== null
  );
}

/** Brands of the deals that hold the slot (reserved or sold), in the overview's deal order. */
export function holders(slot: Pick<VaultSlot, "deals">): string[] {
  return slot.deals.filter((d) => d.hold !== "none").map((d) => d.brand);
}

const deals = (n: number) => (n === 1 ? "1 deal" : `${n} deals`);

/** Who holds the slot, for a card or a row: "Bolt Food, Tazz", "In 2 deals, not sent", "Not in a deal yet". */
export function holdLine(slot: Pick<VaultSlot, "deals">): string {
  const held = holders(slot);
  if (held.length > 0) return held.join(", ");
  if (slot.deals.length === 0) return "Not in a deal yet";
  // A Lost deal or a released one is not "not sent": say only that none holds it.
  return slot.deals.every((d) => d.status === "draft")
    ? `In ${deals(slot.deals.length)}, not sent`
    : `In ${deals(slot.deals.length)}, none holds it`;
}

/** The heading of the panel's deals box. */
export function dealsHeading(slot: Pick<VaultSlot, "deals">): string {
  const sold = slot.deals.find((d) => d.hold === "sold");
  if (sold) return `Sold to ${sold.brand}`;
  const reserving = slot.deals.filter((d) => d.hold === "reserved").length;
  if (reserving > 0) return `Reserved by ${deals(reserving)}`;
  if (slot.deals.length === 0) return "Not in a deal yet";
  return slot.deals.every((d) => d.status === "draft")
    ? `In ${deals(slot.deals.length)}, none sent`
    : `In ${deals(slot.deals.length)}, none holds it`;
}

/** Everything the search looks in, folded like `foldName`. */
function haystack(slot: VaultSlot): string {
  return foldName(
    [
      `Scene ${slot.scene_number}`,
      slot.scene_heading,
      slot.category,
      categoryLabel(slot.category),
      slot.production_title,
      slot.integration_level ? LEVEL_LABEL[slot.integration_level] : "",
      slot.character ?? "",
      ...slot.suggested_brands.map((b) => b.brand),
      ...slot.deals.map((d) => d.brand),
    ].join("\n"),
  );
}

/** The slots every filter keeps; the query ignores case and diacritics. */
export function filterSlots(slots: readonly VaultSlot[], f: VaultFilters): VaultSlot[] {
  const query = foldName(f.query);
  return slots.filter(
    (slot) =>
      (f.state === null || slotState(slot) === f.state) &&
      (f.productionId === null || slot.production_id === f.productionId) &&
      (f.category === null || slot.category === f.category) &&
      (f.level === null || slot.integration_level === f.level) &&
      (query === "" || haystack(slot).includes(query)),
  );
}

export interface ProductionGroup {
  productionId: number;
  title: string;
  type: VaultSlot["production_type"];
  slots: VaultSlot[];
}

/** Slots by production, productions and slots in the order they come. */
export function groupByProduction(slots: readonly VaultSlot[]): ProductionGroup[] {
  const groups = new Map<number, ProductionGroup>();
  for (const slot of slots) {
    let group = groups.get(slot.production_id);
    if (!group) {
      group = {
        productionId: slot.production_id,
        title: slot.production_title,
        type: slot.production_type,
        slots: [],
      };
      groups.set(slot.production_id, group);
    }
    group.slots.push(slot);
  }
  return [...groups.values()];
}

/** The productions the slots come from, for the Production filter, in order. */
export function productionsOf(slots: readonly VaultSlot[]): { id: number; title: string }[] {
  return groupByProduction(slots).map((g) => ({ id: g.productionId, title: g.title }));
}

/** The slots' category keys, unique and sorted by their label. */
export function categoriesOf(slots: readonly VaultSlot[]): string[] {
  return [...new Set(slots.map((s) => s.category))].sort((a, b) =>
    categoryLabel(a).localeCompare(categoryLabel(b)),
  );
}

export const PRODUCTION_TYPE_LABEL: Record<VaultSlot["production_type"], string> = {
  film: "Film",
  youtube_show: "YouTube show",
  music_video: "Music video",
};

/** "1 slot", "3 slots". */
export function slotCount(n: number): string {
  return n === 1 ? "1 slot" : `${n} slots`;
}

// ---------------------------------------------------------------------------------------------
// Own assets (#139): the organization's events and catalog tracks, beside the placements.

export type OwnAsset = components["schemas"]["OwnAsset"];
export type OwnAssetKind = OwnAsset["kind"];
export type TrackCandidate = components["schemas"]["TrackCandidate"];

export type VaultTab = "all" | "placements" | "events" | "tracks";
export const VAULT_TABS: readonly { key: VaultTab; label: string }[] = [
  { key: "all", label: "All" },
  { key: "placements", label: "Placements" },
  { key: "events", label: "Events" },
  { key: "tracks", label: "Catalog tracks" },
];

export const KIND_LABEL: Record<OwnAssetKind, string> = {
  owned_event: "Event",
  music_sync: "Catalog track",
};

/** The tab that lists only assets of this kind. */
export const KIND_TAB: Record<OwnAssetKind, VaultTab> = { owned_event: "events", music_sync: "tracks" };

/** What the panel shows: a slot, an asset, or nothing. Ids of slots and assets can collide. */
export type Selection = { type: "slot"; id: number } | { type: "asset"; id: number } | null;

/** Every tab's count over the whole overview (filters do not change them). */
export function tabCounts(overview: Pick<VaultOverview, "slots" | "assets">): Record<VaultTab, number> {
  const events = overview.assets.filter((a) => a.kind === "owned_event").length;
  const tracks = overview.assets.filter((a) => a.kind === "music_sync").length;
  return {
    all: overview.slots.length + events + tracks,
    placements: overview.slots.length,
    events,
    tracks,
  };
}

/** True when a status, production, category or level filter is on: those only describe placements. */
export function narrowsPlacements(f: VaultFilters): boolean {
  return f.state !== null || f.productionId !== null || f.category !== null || f.level !== null;
}

/** The filters with only the search kept: what the Events and Catalog tracks tabs use. */
export function queryOnly(f: VaultFilters): VaultFilters {
  return { ...NO_FILTERS, query: f.query };
}

/** The assets of one kind whose name (or a track's artist) holds the query, case and diacritics ignored. */
export function assetsOf(assets: readonly OwnAsset[], kind: OwnAssetKind, query: string): OwnAsset[] {
  const q = foldName(query);
  return assets.filter(
    (a) => a.kind === kind && (q === "" || foldName(`${a.name}\n${a.artist ?? ""}`).includes(q)),
  );
}

/** Whether the board shows this asset with these tab and filters. */
export function showsAsset(tab: VaultTab, f: VaultFilters, asset: OwnAsset): boolean {
  if (tab === "placements" || (tab !== "all" && tab !== KIND_TAB[asset.kind])) return false;
  if (tab === "all" && narrowsPlacements(f)) return false;
  return assetsOf([asset], asset.kind, f.query).length === 1;
}

const oneDecimal = (n: number) => n.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** 99985842 → "100.0M views", 52300 → "52.3K views", 1 → "1 view". */
export function viewsLabel(views: number): string {
  if (views >= 999_950) return `${oneDecimal(views / 1_000_000)}M views`;
  if (views >= 1_000) return `${oneDecimal(views / 1_000)}K views`;
  return views === 1 ? "1 view" : `${views} views`;
}

/** "In 1 deal", "In 3 deals", "Not in a deal yet". */
export function assetDealsLine(n: number): string {
  if (n === 0) return "Not in a deal yet";
  return n === 1 ? "In 1 deal" : `In ${n} deals`;
}

/** "Fits 1 scene", "Fits 2 scenes". */
export function fitsLine(n: number): string {
  return n === 1 ? "Fits 1 scene" : `Fits ${n} scenes`;
}

/** "1 event", "2 events", "1 track", "2 tracks". */
export function assetCount(kind: OwnAssetKind, n: number): string {
  const noun = kind === "owned_event" ? "event" : "track";
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

/** The highest price the Vault accepts, as the backend does. */
export const MAX_PRICE_EUR = 1_000_000;

export const PRICE_BOUNDS = "The price must be above €0 and at most €1,000,000.";

function detailOfError(err: ApiError): unknown {
  return err.body && typeof err.body === "object" && "detail" in err.body ? (err.body as { detail: unknown }).detail : null;
}

/** Why the backend refused a price (422): its own sentence, or a readable one for FastAPI's list of reasons. */
export function refusedPriceMessage(err: ApiError): string {
  const detail = detailOfError(err);
  if (typeof detail === "string" && detail) return detail;
  return PRICE_BOUNDS;
}

/** Whether a 422 is about the price field: a sentence naming the price, or a FastAPI reason located at `price_eur`. */
export function isPriceRefusal(err: ApiError): boolean {
  if (err.status !== 422) return false;
  const detail = detailOfError(err);
  if (typeof detail === "string") return /price/i.test(detail);
  return (
    Array.isArray(detail) &&
    detail.some((d) => {
      const loc = d && typeof d === "object" ? (d as { loc?: unknown }).loc : null;
      return Array.isArray(loc) && loc.includes("price_eur");
    })
  );
}

export type Sponsor = components["schemas"]["Sponsor"];

/**
 * The Deal Room with a new brief for `brand` in `category` (#142): "Start an offer with it".
 * Spaces encode as `%20`, which `URLSearchParams` would write as `+`.
 */
export function dealRoomHref(brand: string, category: string): string {
  const query = [["brand", brand.trim()], ["category", category.trim()]]
    .filter(([, value]) => value)
    .map(([name, value]) => `${name}=${encodeURIComponent(value)}`)
    .join("&");
  return query ? `/deal-room?${query}` : "/deal-room";
}

/** Today as `YYYY-MM-DD` in the browser's own time zone, the format of a slot's availability dates. */
export function localToday(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/**
 * Why "Start an offer with it" cannot put this slot in the offer, or null when it can (#142).
 * The same rule as the backend's Tier 2 filter (`vault.query_vault`): a published, safe slot
 * inside its availability dates on `today`. A reserved slot joins Tier 2 only once released.
 */
export function startOfferBlock(
  slot: Pick<VaultSlot, "status" | "safety_flag" | "available_from" | "available_to">,
  today: string,
): string | null {
  if (slot.status === "sold") return "Already sold: an offer cannot include it.";
  if (slot.status === "reserved") return "Reserved by another deal: it joins an offer only once released.";
  if (slot.status !== "published") return "This slot is not published, so an offer cannot include it.";
  if (slot.safety_flag) return "Flagged unsafe: an offer leaves it out.";
  if (slot.available_from && slot.available_from > today) return `Not available until ${slot.available_from}.`;
  if (slot.available_to && slot.available_to < today) return `Availability ended on ${slot.available_to}.`;
  return null;
}

/**
 * The brands a slot's concept preview offers, in order: its suggested brands, then the catalog
 * sponsors of its category. Each brand once (compared with `brandKey`), and never a brand blocked
 * on the slot: the backend refuses its preview.
 */
export function previewBrands(
  slot: Pick<VaultSlot, "category" | "suggested_brands" | "blocked_brands">,
  sponsors: readonly Pick<Sponsor, "brand" | "category">[],
): string[] {
  const seen = new Set(slot.blocked_brands.map((b) => brandKey(b.brand)));
  const category = foldName(slot.category);
  const names = [
    ...slot.suggested_brands.map((b) => b.brand),
    ...sponsors.filter((s) => foldName(s.category) === category).map((s) => s.brand),
  ];
  const brands: string[] = [];
  for (const name of names) {
    const key = brandKey(name);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    brands.push(name.trim());
  }
  return brands;
}
