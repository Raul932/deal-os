"use client";

import { useId } from "react";
import { RotateCcw } from "lucide-react";
import { cpmRange, formatEur, toCents } from "@/lib/pricing";

export interface PriceSliderProps {
  /** The accessible name, e.g. "CPM for Tudor Pavel". */
  label: string;
  valueEur: number;
  /** The CPM the offer was priced at; Reset goes back to it. */
  offerCpmEur: number;
  onChange(cpmEur: number): void;
  onReset(): void;
  /** A Won deal (#131): only the CPM is shown, no slider. */
  disabled?: boolean;
}

/**
 * A creator's CPM, 50%–200% of the offer's on a €0.50 grid. Purely local: it reports the
 * value and never fetches. An off-grid offer CPM (e.g. €12.25) is shown as is; the thumb
 * snaps to the grid only when the user moves it.
 */
export function PriceSlider({ label, valueEur, offerCpmEur, onChange, onReset, disabled = false }: PriceSliderProps) {
  const id = useId();
  const { min, max, step } = cpmRange(offerCpmEur);
  const edited = valueEur !== offerCpmEur;

  return (
    <div className="flex flex-col gap-1">
      <div className="flex min-h-11 items-center justify-between gap-2">
        {/* The input's aria-label names it; this is the visible value. */}
        <label htmlFor={id} className="text-sm font-medium tabular-nums">
          {`${formatEur(toCents(valueEur))} CPM`}
        </label>
        {edited && !disabled && (
          <button
            type="button"
            onClick={onReset}
            aria-label="Reset CPM"
            className="inline-flex min-h-11 items-center gap-1 rounded-md px-2 text-sm text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <RotateCcw aria-hidden className="size-4" />
            Reset
          </button>
        )}
      </div>
      {/* A Won deal's CPM is fixed: the value alone, no greyed-out range (#221). */}
      {!disabled && (
        <input
          id={id}
          type="range"
          aria-label={label}
          min={min}
          max={max}
          step={step}
          value={valueEur}
          onChange={(e) => onChange(Number(e.currentTarget.value))}
          className="h-11 w-full cursor-pointer accent-primary"
        />
      )}
    </div>
  );
}
