"use client";

import { useState, useSyncExternalStore } from "react";

import { LAYOUT_KEY, NO_FILTERS, filterSlots, parseLayout, type VaultFilters as Filters, type VaultLayout, type VaultOverview } from "@/lib/vault";
import { VaultFilters } from "./VaultFilters";
import { VaultSlotPanel } from "./VaultSlotPanel";
import { VaultSlots } from "./VaultSlots";
import { VaultTiles } from "./VaultTiles";

// The layout lives in localStorage (`vault-view`). The server renders Cards; the browser reads
// the stored choice after hydration, so the two never disagree. Without storage (private mode,
// blocked) the choice is kept in memory for the visit.
const listeners = new Set<() => void>();
let fallback: VaultLayout = "cards";

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

function readLayout(): VaultLayout {
  try {
    return parseLayout(window.localStorage.getItem(LAYOUT_KEY));
  } catch {
    return fallback;
  }
}

function writeLayout(layout: VaultLayout) {
  fallback = layout;
  try {
    window.localStorage.setItem(LAYOUT_KEY, layout);
  } catch {
    // Storage is blocked: the in-memory fallback carries the choice.
  }
  for (const listener of listeners) listener();
}

const serverLayout = (): VaultLayout => "cards";

/** The Vault board: tiles, filters, the slots as cards or a list, and the chosen slot's panel. */
export function VaultBoard({ overview }: { overview: VaultOverview }) {
  const layout = useSyncExternalStore(subscribe, readLayout, serverLayout);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [selectedId, setSelectedId] = useState<number | null>(overview.slots[0]?.id ?? null);
  // What the last take-out said: its slot has left the Vault, and with it the panel.
  const [notice, setNotice] = useState<string | null>(null);

  const shown = filterSlots(overview.slots, filters);
  const selected = overview.slots.find((s) => s.id === selectedId) ?? null;

  function select(id: number) {
    setSelectedId(id);
    setNotice(null);
  }

  return (
    <div className="flex flex-col gap-5">
      <VaultTiles
        totals={overview.totals}
        state={filters.state}
        onState={(state) => setFilters({ ...filters, state })}
      />
      <VaultFilters
        slots={overview.slots}
        filters={filters}
        onChange={setFilters}
        layout={layout}
        onLayout={writeLayout}
      />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <VaultSlots
          slots={shown}
          layout={layout}
          selectedId={selected?.id ?? null}
          onSelect={select}
          onClear={() => setFilters(NO_FILTERS)}
        />
        <div className="lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto">
          {selected ? (
            <VaultSlotPanel key={selected.id} slot={selected} onTakenOut={setNotice} />
          ) : (
            <div className="flex flex-col gap-2 rounded-xl border border-dashed border-border p-4 text-sm">
              <p className="text-muted-foreground">
                Pick a slot to see why it is worth its price and where it is being sold.
              </p>
              {notice && (
                <p role="status" className="text-severity-clean">
                  {notice}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
