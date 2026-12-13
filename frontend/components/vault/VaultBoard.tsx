"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import {
  KIND_TAB,
  LAYOUT_KEY,
  NO_FILTERS,
  assetsOf,
  filterSlots,
  narrowsPlacements,
  parseLayout,
  previewBrands,
  queryOnly,
  showsAsset,
  tabCounts,
  type OwnAsset,
  type Selection,
  type Sponsor,
  type VaultFilters as Filters,
  type VaultLayout,
  type VaultOverview,
  type VaultTab,
} from "@/lib/vault";
import { useRefreshWhile } from "@/lib/use-refresh-while";
import { AssetForm, type AssetFormResult } from "./AssetForm";
import { AssetPanel } from "./AssetPanel";
import { NoPlacements } from "./NoPlacements";
import { VaultAssets } from "./VaultAssets";
import { VaultFilters } from "./VaultFilters";
import { VaultSlotPanel } from "./VaultSlotPanel";
import { VaultSlots } from "./VaultSlots";
import { VaultTabs, tabId } from "./VaultTabs";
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

/** The first slot, else the first asset: what the panel shows on load. */
function firstSelection(overview: VaultOverview): Selection {
  const slot = overview.slots[0];
  if (slot) return { type: "slot", id: slot.id };
  const asset = overview.assets[0];
  return asset ? { type: "asset", id: asset.id } : null;
}

/**
 * The Vault board: tiles, tabs, filters, the slots as cards or a list, the events and catalog
 * tracks, and the chosen slot's or asset's panel. "Add an asset" and an asset's Edit open the
 * asset form; what it saves or deletes reaches the list through `router.refresh()`. A catalog
 * track just added is read at once (its theme and categories); `categories` are the sponsor
 * categories a track can be given.
 */
export function VaultBoard({
  overview,
  sponsors = [],
  categories = [],
}: {
  overview: VaultOverview;
  /** The sponsor catalog: a slot's concept preview also offers the brands of its category. */
  sponsors?: readonly Sponsor[];
  categories?: readonly string[];
}) {
  const router = useRouter();
  // A card whose picture is being made fills in without a reload.
  const { gaveUp } = useRefreshWhile(overview.slots.some((s) => s.image_pending), 4000);
  const idBase = useId();
  const listId = `${idBase}-list`;
  const layout = useSyncExternalStore(subscribe, readLayout, serverLayout);
  const [tab, setTab] = useState<VaultTab>("all");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [selection, setSelection] = useState<Selection>(() => firstSelection(overview));
  // What the last take-out, save or delete said, shown while the panel is empty.
  const [notice, setNotice] = useState<string | null>(null);
  const [form, setForm] = useState<{ open: boolean; asset: OwnAsset | null }>({ open: false, asset: null });
  // The catalog track just added: its panel reads the song once.
  const [toRead, setToRead] = useState<number | null>(null);

  const placements = tab === "all" || tab === "placements";
  const assetsShown = tab !== "placements" && !(tab === "all" && narrowsPlacements(filters));
  const shown = filterSlots(overview.slots, filters);
  const events = assetsOf(overview.assets, "owned_event", filters.query);
  const tracks = assetsOf(overview.assets, "music_sync", filters.query);
  const selectedSlot =
    selection?.type === "slot" ? (overview.slots.find((s) => s.id === selection.id) ?? null) : null;
  const selectedAsset =
    selection?.type === "asset" ? (overview.assets.find((a) => a.id === selection.id) ?? null) : null;
  const searching = filters.query.trim() !== "";

  function select(next: Selection) {
    setSelection(next);
    setNotice(null);
  }

  function chooseTab(next: VaultTab) {
    setTab(next);
    // Status, production, category and level describe placements only.
    if (next === "events" || next === "tracks") setFilters(queryOnly(filters));
  }

  function chooseState(state: Filters["state"]) {
    setFilters({ ...filters, state });
    if (!placements) setTab("placements");
  }

  function closeForm(result: AssetFormResult | null) {
    setForm((f) => ({ ...f, open: false }));
    if (!result) return;
    if (result.type === "saved") {
      const { asset } = result;
      // Make sure the saved asset is in view: its own tab, no filter hiding it.
      if (!showsAsset(tab, filters, asset)) {
        setTab(KIND_TAB[asset.kind]);
        setFilters(NO_FILTERS);
      }
      setSelection({ type: "asset", id: asset.id });
      setNotice(`Saved ${asset.name}.`);
      if (form.asset === null && asset.kind === "music_sync") setToRead(asset.id);
    } else {
      setSelection(null);
      setNotice(`Deleted ${result.name}. Saved deals keep it.`);
    }
    router.refresh();
  }

  const assetEmpty = (noun: string) =>
    searching ? `No ${noun} matches the search.` : `No ${noun} yet. Add one with "Add an asset".`;

  return (
    <div className="flex flex-col gap-5">
      <VaultTiles totals={overview.totals} state={filters.state} onState={chooseState} />
      {gaveUp && (
        <p role="status" className="text-sm text-muted-foreground">
          Preview is taking longer, reload later.
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 flex-1">
          <VaultTabs tab={tab} counts={tabCounts(overview)} onTab={chooseTab} idBase={idBase} panelId={listId} />
        </div>
        <Button type="button" onClick={() => setForm({ open: true, asset: null })} className="min-h-10 gap-1.5 px-4">
          <Plus aria-hidden className="size-4" />
          Add an asset
        </Button>
      </div>
      <VaultFilters
        slots={overview.slots}
        filters={filters}
        onChange={setFilters}
        layout={layout}
        onLayout={writeLayout}
        placements={placements}
      />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div id={listId} role="tabpanel" aria-labelledby={tabId(idBase, tab)} className="flex min-w-0 flex-col gap-3">
          {placements &&
            (overview.slots.length === 0 ? (
              <NoPlacements />
            ) : (
              <VaultSlots
                slots={shown}
                layout={layout}
                selectedId={selection?.type === "slot" ? selection.id : null}
                onSelect={(id) => select({ type: "slot", id })}
                onClear={() => setFilters(NO_FILTERS)}
              />
            ))}
          {assetsShown && tab !== "tracks" && (
            <VaultAssets
              title="Events"
              kind="owned_event"
              assets={events}
              selectedId={selection?.type === "asset" ? selection.id : null}
              onSelect={(id) => select({ type: "asset", id })}
              empty={tab === "events" ? assetEmpty("event") : undefined}
            />
          )}
          {assetsShown && tab !== "events" && (
            <VaultAssets
              title="Catalog tracks"
              kind="music_sync"
              assets={tracks}
              selectedId={selection?.type === "asset" ? selection.id : null}
              onSelect={(id) => select({ type: "asset", id })}
              empty={tab === "tracks" ? assetEmpty("track") : undefined}
            />
          )}
          {tab === "all" && narrowsPlacements(filters) && overview.assets.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Events and catalog tracks are hidden while a placement filter is on.
            </p>
          )}
        </div>
        <div className="lg:sticky lg:top-4 lg:max-h-[calc(100dvh-7.5rem)] lg:overflow-y-auto">
          {selectedSlot ? (
            <VaultSlotPanel
              key={`slot-${selectedSlot.id}`}
              slot={selectedSlot}
              brands={previewBrands(selectedSlot, sponsors)}
              onTakenOut={setNotice}
            />
          ) : selectedAsset ? (
            <AssetPanel
              key={`asset-${selectedAsset.id}`}
              asset={selectedAsset}
              onEdit={() => setForm({ open: true, asset: selectedAsset })}
              categories={categories}
              autoRead={selectedAsset.id === toRead}
              onAutoRead={() => setToRead(null)}
            />
          ) : (
            <div className="flex flex-col gap-2 rounded-xl border border-dashed border-border p-4 text-sm">
              <p className="text-muted-foreground">
                Pick a slot or an asset to see what it is worth and where it is being sold.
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
      <AssetForm open={form.open} asset={form.asset} onClose={closeForm} />
    </div>
  );
}
