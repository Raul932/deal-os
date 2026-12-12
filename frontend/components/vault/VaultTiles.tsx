"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import { cn } from "@/lib/utils";
import { STATE_LABEL, slotCount, type SlotState, type VaultOverview } from "@/lib/vault";

/** The dot and bar colour of each Vault status. */
export const STATE_TONE: Record<SlotState, { dot: string; bar: string }> = {
  published: { dot: "bg-primary", bar: "bg-primary" },
  reserved: { dot: "bg-severity-soft", bar: "bg-severity-soft" },
  sold: { dot: "bg-severity-clean", bar: "bg-severity-clean" },
};

const STATUS_TILES: readonly { state: SlotState; key: "available" | "reserved" | "sold" }[] = [
  { state: "published", key: "available" },
  { state: "reserved", key: "reserved" },
  { state: "sold", key: "sold" },
];

const tile = "flex min-w-0 flex-col gap-0.5 rounded-xl border bg-card px-4 py-3 text-left";
const eur = (value: number) => formatEurWhole(toCents(value));

/**
 * The four tiles of a placement's life, from review to sold: the backend's count and value of
 * each. Available, Reserved and Sold filter the slots; pressing the pressed one clears it.
 */
export function VaultTiles({
  totals,
  state,
  onState,
}: {
  totals: VaultOverview["totals"];
  state: SlotState | null;
  onState(s: SlotState | null): void;
}) {
  return (
    <div className="flex flex-col gap-2.5">
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Link
          href="/script-to-sponsors"
          className={cn(
            tile,
            "border-dashed border-border outline-none hover:border-input focus-visible:ring-3 focus-visible:ring-ring/50",
          )}
        >
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            <span aria-hidden className="size-2 rounded-full bg-muted-foreground" />
            In review
          </span>
          <span className="text-xl font-semibold tracking-tight tabular-nums">{eur(totals.in_review.value_eur)}</span>
          <span className="text-xs text-muted-foreground tabular-nums">{slotCount(totals.in_review.count)}</span>
          <span className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-primary">
            Review in Script-to-Sponsors
            <ArrowRight aria-hidden className="size-3.5" />
          </span>
        </Link>
        {STATUS_TILES.map(({ state: s, key }) => {
          const pressed = state === s;
          return (
            <button
              key={s}
              type="button"
              aria-pressed={pressed}
              onClick={() => onState(pressed ? null : s)}
              className={cn(
                tile,
                "cursor-pointer outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
                pressed ? "border-primary bg-primary/10" : "border-border hover:border-input",
              )}
            >
              <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
                <span aria-hidden className={cn("size-2 rounded-full", STATE_TONE[s].dot)} />
                {STATE_LABEL[s]}
              </span>
              <span className="text-xl font-semibold tracking-tight tabular-nums">{eur(totals[key].value_eur)}</span>
              <span className="text-xs text-muted-foreground tabular-nums">{slotCount(totals[key].count)}</span>
            </button>
          );
        })}
      </div>
      {/* The same split by value: each segment grows by its backend value, no sums here. */}
      <div aria-hidden className="flex h-1.5 gap-0.5 overflow-hidden rounded-full bg-muted">
        {STATUS_TILES.map(({ state: s, key }) =>
          totals[key].value_eur > 0 ? (
            <span key={s} className={cn("h-full basis-0", STATE_TONE[s].bar)} style={{ flexGrow: totals[key].value_eur }} />
          ) : null,
        )}
      </div>
    </div>
  );
}
