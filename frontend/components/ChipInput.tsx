"use client";

import { X } from "lucide-react";
import { useId, useState, type KeyboardEvent } from "react";

import { addChip, removeChip } from "@/lib/brief-form";
import { cn } from "@/lib/utils";

export interface ChipInputProps {
  label: string;
  values: readonly string[];
  onChange: (values: string[]) => void;
  placeholder?: string;
  /** Turns typed text into a chip value, or `null` to refuse it (then `invalidHint` shows). */
  normalize?: (raw: string) => string | null;
  invalidHint?: string;
  /** A comma adds the chip too. Off for free text, like exclusions, that may contain commas. */
  commaSeparates?: boolean;
  disabled?: boolean;
}

/** Removable chips with a field that adds one on Enter (and on comma, unless turned off). */
export function ChipInput({
  label,
  values,
  onChange,
  placeholder = "Type and press Enter",
  normalize,
  invalidHint,
  commaSeparates = true,
  disabled = false,
}: ChipInputProps) {
  const [draft, setDraft] = useState("");
  const [invalid, setInvalid] = useState(false);
  const hintId = useId();

  function commit() {
    if (!draft.trim()) return;
    const value = normalize ? normalize(draft) : draft;
    if (value === null) {
      setInvalid(true);
      return;
    }
    const next = addChip(values, value);
    if (next.length !== values.length) onChange(next);
    setDraft("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter" || (commaSeparates && event.key === ",")) {
      event.preventDefault();
      commit();
    }
  }

  return (
    <fieldset disabled={disabled} className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-medium">{label}</legend>
      {values.length > 0 ? (
        <ul className="flex flex-wrap gap-2">
          {values.map((value) => (
            <li
              key={value}
              className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-2xl border border-border bg-secondary py-1 pr-1 pl-3 text-sm text-secondary-foreground"
            >
              <span className="min-w-0 break-words">{value}</span>
              <button
                type="button"
                aria-label={`Remove ${value}`}
                onClick={() => onChange(removeChip(values, value))}
                className="relative grid size-6 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors after:absolute after:-inset-2.5 hover:bg-foreground/10 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50"
              >
                <X aria-hidden className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <input
        type="text"
        value={draft}
        placeholder={placeholder}
        aria-label={`Add to ${label}`}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid && invalidHint ? hintId : undefined}
        onChange={(event) => {
          setDraft(event.target.value);
          setInvalid(false);
        }}
        onKeyDown={onKeyDown}
        onBlur={commit}
        className={cn(
          "h-11 w-full rounded-lg border border-input bg-transparent px-3 text-sm placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50",
          invalid && "border-destructive",
        )}
      />
      {invalid && invalidHint ? (
        <p id={hintId} className="text-sm text-destructive">
          {invalidHint}
        </p>
      ) : null}
    </fieldset>
  );
}
