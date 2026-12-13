"use client";

import { Clapperboard, Loader2, TriangleAlert } from "lucide-react";

import { categoryLabel } from "@/lib/creator-pricing";
import { toCents } from "@/lib/pricing";
import { formatEurWhole, LEVEL_LABEL } from "@/lib/production";
import { cn } from "@/lib/utils";
import {
  PRODUCTION_TYPE_LABEL,
  STATE_LABEL,
  groupByProduction,
  holdLine,
  slotCount,
  slotState,
  type SlotState,
  type VaultLayout,
  type VaultSlot,
} from "@/lib/vault";
import { STATE_TONE } from "./VaultTiles";

/** A slot's Vault status: Available, Reserved or Sold, with its tile's colour. */
export function StatePill({ state }: { state: SlotState }) {
  return (
    <span
      data-state={state}
      className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap"
    >
      <span aria-hidden className={cn("size-1.5 rounded-full", STATE_TONE[state].dot)} />
      {STATE_LABEL[state]}
    </span>
  );
}

/** An unsafe scene (set by an analysis re-run): the slot keeps its status, so say it loudly. */
export function SafetyFlag({ slot, detail }: { slot: VaultSlot; detail?: boolean }) {
  if (!slot.safety_flag) return null;
  const reason = slot.safety_reason ?? "no brand placement";
  return (
    <span title={reason} className="inline-flex items-center gap-1.5 text-xs font-medium text-severity-hard">
      <TriangleAlert aria-hidden className="size-3.5 shrink-0" />
      {detail ? `Unsafe scene: ${reason}` : "Flagged unsafe"}
    </span>
  );
}

const eur = (value: number) => formatEurWhole(toCents(value));
const level = (slot: VaultSlot) => (slot.integration_level ? LEVEL_LABEL[slot.integration_level] : null);
/** The card's picture, chosen by the server: the buyer's or a suggested brand's concept
 * preview, or an unbranded still of the scene. While it is being made the card says so. */
function Preview({ slot, compact }: { slot: VaultSlot; compact?: boolean }) {
  if (slot.image_url) {
    const label = !slot.image_brand
      ? "Scene still"
      : slot.image_kind === "suggested"
        ? `Concept preview · suggested for ${slot.image_brand}`
        : `Concept preview · ${slot.image_brand}`;
    return (
      <>
        {/* eslint-disable-next-line @next/next/no-img-element -- remote preview, any host */}
        <img
          src={slot.image_url}
          alt={slot.image_brand ? `${slot.image_brand} concept preview` : "Scene still"}
          loading="lazy"
          className="size-full object-cover"
        />
        {!compact && (
          <span className="absolute bottom-2 left-2 rounded-md bg-background/85 px-2 py-0.5 text-xs font-medium">
            {label}
          </span>
        )}
      </>
    );
  }
  if (slot.image_pending) {
    return (
      <span className="flex size-full flex-col items-center justify-center gap-1.5 text-xs text-muted-foreground">
        <Loader2 aria-hidden className={cn("animate-spin motion-reduce:animate-none", compact ? "size-4" : "size-5")} />
        {compact ? <span className="sr-only">Making preview…</span> : "Making preview…"}
      </span>
    );
  }
  return (
    <span className="flex size-full flex-col items-center justify-center gap-1.5 text-xs text-muted-foreground">
      <Clapperboard aria-hidden className={compact ? "size-4" : "size-5"} />
      {!compact && "No preview yet"}
    </span>
  );
}

function SlotCardButton({ slot, selected, onSelect }: { slot: VaultSlot; selected: boolean; onSelect(): void }) {
  const state = slotState(slot);
  return (
    <button
      type="button"
      aria-current={selected ? "true" : undefined}
      onClick={onSelect}
      className={cn(
        "flex min-w-0 flex-col overflow-hidden rounded-lg border bg-background text-left outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
        selected ? "border-primary" : "border-border hover:border-input",
      )}
    >
      <span className="relative block aspect-video bg-muted">
        <Preview slot={slot} />
      </span>
      <span className="flex flex-col gap-1.5 p-3">
        <span className="text-sm">
          <span className="font-semibold">{categoryLabel(slot.category)}</span>
          {level(slot) && <span className="text-muted-foreground">{` · ${level(slot)}`}</span>}
        </span>
        <span className="truncate text-xs text-muted-foreground">{`Scene ${slot.scene_number} · ${slot.scene_heading}`}</span>
        <span className="flex items-center gap-2">
          <StatePill state={state} />
          <span className="ml-auto font-semibold tabular-nums">{eur(slot.value_eur)}</span>
        </span>
        <span className="truncate text-xs text-muted-foreground">{holdLine(slot)}</span>
        <SafetyFlag slot={slot} />
      </span>
    </button>
  );
}

function SlotRowButton({ slot, selected, onSelect }: { slot: VaultSlot; selected: boolean; onSelect(): void }) {
  const facts = [categoryLabel(slot.category), level(slot), slot.character].filter(Boolean).join(" · ");
  return (
    <button
      type="button"
      aria-current={selected ? "true" : undefined}
      onClick={onSelect}
      className={cn(
        "grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2.5 text-left outline-none last:border-b-0 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset sm:grid-cols-[3.5rem_minmax(0,1.5fr)_3rem_5.5rem_minmax(7rem,1fr)]",
        selected ? "bg-primary/10" : "hover:bg-muted/40",
      )}
    >
      <span className="relative hidden h-9 w-14 overflow-hidden rounded-md bg-muted sm:block">
        <Preview slot={slot} compact />
      </span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{`Scene ${slot.scene_number} · ${slot.scene_heading}`}</span>
        <span className="block truncate text-xs text-muted-foreground">{facts}</span>
      </span>
      <span className="hidden text-sm text-muted-foreground tabular-nums sm:block">
        {slot.fit_score != null ? `${slot.fit_score}/10` : ""}
      </span>
      <span className="text-right text-sm font-semibold tabular-nums">{eur(slot.value_eur)}</span>
      <span className="col-span-2 flex min-w-0 flex-col items-start gap-0.5 sm:col-span-1">
        <StatePill state={slotState(slot)} />
        <span className="max-w-full truncate text-xs text-muted-foreground">{holdLine(slot)}</span>
        <SafetyFlag slot={slot} />
      </span>
    </button>
  );
}

/** The filtered slots grouped by production, as cards or as list rows; each opens the slot panel. */
export function VaultSlots({
  slots,
  layout,
  selectedId,
  onSelect,
  onClear,
}: {
  slots: readonly VaultSlot[];
  layout: VaultLayout;
  selectedId: number | null;
  onSelect(id: number): void;
  onClear(): void;
}) {
  if (slots.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
        No slot matches.{" "}
        <button
          type="button"
          onClick={onClear}
          className="font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          Clear the filters
        </button>
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      {groupByProduction(slots).map((group) => (
        <section
          key={group.productionId}
          aria-label={group.title}
          className="overflow-hidden rounded-xl border border-border bg-card"
        >
          <header className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1 border-b border-border px-4 py-2.5">
            <h2 className="text-sm font-semibold">{group.title}</h2>
            <span className="text-xs text-muted-foreground">{PRODUCTION_TYPE_LABEL[group.type]}</span>
            <span className="ml-auto text-xs text-muted-foreground tabular-nums">{slotCount(group.slots.length)}</span>
          </header>
          {layout === "cards" ? (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(12.5rem,1fr))] gap-2.5 p-3">
              {group.slots.map((slot) => (
                <SlotCardButton
                  key={slot.id}
                  slot={slot}
                  selected={slot.id === selectedId}
                  onSelect={() => onSelect(slot.id)}
                />
              ))}
            </div>
          ) : (
            <div>
              {group.slots.map((slot) => (
                <SlotRowButton
                  key={slot.id}
                  slot={slot}
                  selected={slot.id === selectedId}
                  onSelect={() => onSelect(slot.id)}
                />
              ))}
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
