"use client";

import { LayoutGrid, List, Search } from "lucide-react";

import { categoryLabel } from "@/lib/creator-pricing";
import { LEVEL_LABEL } from "@/lib/production";
import { cn } from "@/lib/utils";
import {
  NO_FILTERS,
  categoriesOf,
  isFiltered,
  productionsOf,
  type SlotLevel,
  type VaultFilters as Filters,
  type VaultLayout,
  type VaultSlot,
} from "@/lib/vault";

const LEVELS: readonly SlotLevel[] = ["subtle", "prop", "hero"];
const LAYOUTS: readonly { key: VaultLayout; label: string; Icon: typeof List }[] = [
  { key: "cards", label: "Cards", Icon: LayoutGrid },
  { key: "list", label: "List", Icon: List },
];

const control =
  "h-9 rounded-lg border border-input bg-background text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** Search, Production, Category and Level over the overview's slots, and the Cards | List switch. */
export function VaultFilters({
  slots,
  filters,
  onChange,
  layout,
  onLayout,
  placements = true,
}: {
  slots: readonly VaultSlot[];
  filters: Filters;
  onChange(f: Filters): void;
  layout: VaultLayout;
  onLayout(l: VaultLayout): void;
  /** False on the Events and Catalog tracks tabs: only the search applies there. */
  placements?: boolean;
}) {
  const productions = productionsOf(slots);
  const categories = categoriesOf(slots);
  const set = (patch: Partial<Filters>) => onChange({ ...filters, ...patch });

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="relative w-full sm:w-60">
        <Search
          aria-hidden
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
        />
        <input
          type="search"
          aria-label="Search the Vault"
          placeholder={placements ? "Search scene, category, brand, asset" : "Search by name"}
          value={filters.query}
          onChange={(e) => set({ query: e.target.value })}
          className={cn(control, "w-full pr-3 pl-9 placeholder:text-muted-foreground")}
        />
      </div>
      {placements && (
        <>
          <select
            aria-label="Production"
            value={filters.productionId ?? ""}
            onChange={(e) => set({ productionId: e.target.value === "" ? null : Number(e.target.value) })}
            className={cn(control, "max-w-56 px-2.5")}
          >
            <option value="">Any production</option>
            {productions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          <select
            aria-label="Category"
            value={filters.category ?? ""}
            onChange={(e) => set({ category: e.target.value === "" ? null : e.target.value })}
            className={cn(control, "max-w-48 px-2.5")}
          >
            <option value="">Any category</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
          <select
            aria-label="Integration level"
            value={filters.level ?? ""}
            onChange={(e) => set({ level: e.target.value === "" ? null : (e.target.value as SlotLevel) })}
            className={cn(control, "px-2.5")}
          >
            <option value="">Any level</option>
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {LEVEL_LABEL[l]}
              </option>
            ))}
          </select>
        </>
      )}
      {isFiltered(filters) && (
        <button
          type="button"
          onClick={() => onChange(NO_FILTERS)}
          className="inline-flex h-9 items-center rounded-lg px-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          Clear filters
        </button>
      )}
      {placements && (
        <div role="group" aria-label="Layout" className="ml-auto inline-flex overflow-hidden rounded-lg border border-input">
          {LAYOUTS.map(({ key, label, Icon }) => (
            <button
              key={key}
              type="button"
              aria-pressed={layout === key}
              onClick={() => onLayout(key)}
              className={cn(
                "inline-flex h-9 items-center gap-1.5 px-3 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                layout === key ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon aria-hidden className="size-4" />
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
