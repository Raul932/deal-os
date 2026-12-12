"use client";

import { useId } from "react";
import { RotateCcw } from "lucide-react";
import { formatEur, toCents } from "@/lib/pricing";

export interface PriceSliderProps {
  /** The accessible name, e.g. "CPM for Tudor Pavel" or "Fee for Majii". */
  label: string;
  /** What the slider moves: a CPM creator's CPM, or a base-fee creator's fee. */
  unit: "CPM" | "Fee";
  valueEur: number;
  /** The value the offer was priced at; Reset goes back to it. */
  offerValueEur: number;
  /** From `cpmRange` or `feeRange` in `lib/pricing.ts`. */
  range: { min: number; max: number; step: number };
  onChange(valueEur: number): void;
  onReset(): void;
}

/**
 * A creator's CPM or base fee, on the grid of `range`. Purely local: it reports the value and
 * never fetches. An off-grid offer value (e.g. a €12.25 CPM) is shown as is; the thumb snaps to
 * the grid only when the user moves it.
 */
export function PriceSlider({ label, unit, valueEur, offerValueEur, range, onChange, onReset }: PriceSliderProps) {
  const id = useId();
  const edited = valueEur !== offerValueEur;
  const shown = formatEur(toCents(valueEur));

  return (
    <div className="flex flex-col gap-1">
      <div className="flex min-h-11 items-center justify-between gap-2">
        {/* The input's aria-label names it; this is the visible value. */}
        <label htmlFor={id} className="text-sm font-medium tabular-nums">
          {unit === "CPM" ? `${shown} CPM` : `Fee ${shown}`}
        </label>
        {edited && (
          <button
            type="button"
            onClick={onReset}
            aria-label={unit === "CPM" ? "Reset CPM" : "Reset fee"}
            className="inline-flex min-h-11 items-center gap-1 rounded-md px-2 text-sm text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <RotateCcw aria-hidden className="size-4" />
            Reset
          </button>
        )}
      </div>
      <input
        id={id}
        type="range"
        aria-label={label}
        min={range.min}
        max={range.max}
        step={range.step}
        value={valueEur}
        onChange={(e) => onChange(Number(e.currentTarget.value))}
        className="h-11 w-full cursor-pointer accent-primary"
      />
    </div>
  );
}
