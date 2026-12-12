"use client";

import { useId, useState } from "react";
import { RotateCcw } from "lucide-react";
import { MAX_FEE_EUR } from "@/lib/pricing";

export interface FeeEditorProps {
  /** The accessible name, e.g. "Base fee for Sorina Vlad". */
  label: string;
  valueEur: number;
  /** The base fee of the run; Reset goes back to it. */
  runFeeEur: number;
  onChange(feeEur: number): void;
  onReset(): void;
  /** A Won deal (#131): the fee shows and cannot change. */
  disabled?: boolean;
}

/**
 * A base-fee creator's fee in euros. Purely local, like the CPM slider: it reports a valid
 * value (above 0, at most the backend's ceiling) and never fetches. Text that is not a valid
 * fee stays in the box but is not reported, so the price on screen is always a real one.
 */
export function FeeEditor({ label, valueEur, runFeeEur, onChange, onReset, disabled = false }: FeeEditorProps) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const edited = valueEur !== runFeeEur;

  function change(text: string) {
    setDraft(text);
    const fee = Number(text);
    if (text.trim() !== "" && Number.isFinite(fee) && fee > 0 && fee <= MAX_FEE_EUR) onChange(fee);
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex min-h-11 items-center justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium">
          Base fee (€)
        </label>
        {edited && !disabled && (
          <button
            type="button"
            onClick={() => {
              setDraft(null);
              onReset();
            }}
            aria-label="Reset fee"
            className="inline-flex min-h-11 items-center gap-1 rounded-md px-2 text-sm text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <RotateCcw aria-hidden className="size-4" />
            Reset
          </button>
        )}
      </div>
      <input
        id={id}
        type="number"
        inputMode="decimal"
        aria-label={label}
        min={0.01}
        max={MAX_FEE_EUR}
        step={0.01}
        value={draft ?? String(valueEur)}
        disabled={disabled}
        onChange={(e) => change(e.currentTarget.value)}
        onBlur={() => setDraft(null)}
        className="h-11 w-full rounded-md border border-input bg-background px-3 text-sm tabular-nums outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50"
      />
    </div>
  );
}
