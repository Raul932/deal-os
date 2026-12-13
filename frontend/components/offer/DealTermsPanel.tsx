"use client";

import { cn } from "cn";
import {
  EXCLUSIVITY_LENGTHS,
  exclusivityName,
  type DealTerms,
  type Exclusivity,
  type TermOptions,
} from "@/lib/deal-terms";

export interface DealTermsPanelProps {
  terms: DealTerms;
  /** The configured factor of every term (`Offer.term_options`). */
  options: TermOptions;
  onChange(terms: DealTerms): void;
  disabled?: boolean;
}

const CHOICE =
  "min-h-11 rounded-md px-4 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50";

/**
 * The deal's terms on the deal page (#131): exclusivity (none, 3 or 6 months), usage rights and
 * peak season, each with its factor. A change reprices every creator on the page at once; Save
 * sends the terms with the edits.
 */
export function DealTermsPanel({ terms, options, onChange, disabled = false }: DealTermsPanelProps) {
  const lengths: { value: Exclusivity; label: string }[] = [
    { value: "none", label: "None" },
    ...EXCLUSIVITY_LENGTHS.filter((l) => options.exclusivity[l] !== undefined).map((l) => ({
      value: l,
      label: `${exclusivityName(l)} × ${options.exclusivity[l]}`,
    })),
  ];

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
      <div role="group" aria-label="Exclusivity" className="flex flex-col gap-2">
        <p className="text-sm font-medium">Exclusivity</p>
        <div className="inline-flex w-fit flex-wrap gap-1 rounded-lg bg-muted p-1">
          {lengths.map(({ value, label }) => {
            const pressed = terms.exclusivity === value;
            return (
              <button
                key={value}
                type="button"
                aria-pressed={pressed}
                disabled={disabled}
                onClick={() => onChange({ ...terms, exclusivity: value })}
                className={cn(
                  CHOICE,
                  "tabular-nums",
                  pressed ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      <TermCheckbox
        label="The brand may run the content as paid ads"
        term="Usage rights"
        factor={options.usage_rights}
        checked={terms.usage_rights}
        disabled={disabled}
        onChange={(checked) => onChange({ ...terms, usage_rights: checked })}
      />
      <TermCheckbox
        label="The campaign runs in Q4"
        term="Peak season"
        factor={options.peak_season}
        checked={terms.peak_season}
        disabled={disabled}
        onChange={(checked) => onChange({ ...terms, peak_season: checked })}
      />

      <p className="text-sm text-pretty text-muted-foreground">
        {"Each term multiplies every creator's price. Slots, events and tracks are not surcharged."}
      </p>
    </div>
  );
}

function TermCheckbox({
  label,
  term,
  factor,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  term: string;
  factor: number;
  checked: boolean;
  disabled: boolean;
  onChange(checked: boolean): void;
}) {
  return (
    <label className={cn("flex min-h-11 items-center gap-3 text-sm", disabled ? "opacity-50" : "cursor-pointer")}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        className="size-5 shrink-0 accent-primary"
      />
      <span className="flex-1">{label}</span>
      <span className="text-muted-foreground tabular-nums">
        {term} × {factor}
      </span>
    </label>
  );
}
