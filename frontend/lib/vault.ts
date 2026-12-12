/**
 * Rules of the Inventory Vault screen (`GET /api/vault/overview`): the filters, the grouping by
 * production and the lines that say who holds a slot. No React and no euro arithmetic here:
 * every count and value comes from the backend.
 */
import { foldName } from "./brief-form";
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
