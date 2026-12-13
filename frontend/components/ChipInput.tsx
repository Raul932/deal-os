"use client";

import { Plus, X } from "lucide-react";
import { useId, useState, type KeyboardEvent, type ReactNode } from "react";

import { addChip, removeChip } from "@/lib/brief-form";
import { cn } from "@/lib/utils";

export type ChipTone = "muted" | "primary" | "block";

// v0 `deal/tag-list.tsx` lines 29–33.
const TONE: Record<ChipTone, string> = {
  muted: "bg-surface-2 text-foreground ring-border",
  block: "bg-block/10 text-block ring-block/25",
  primary: "bg-primary/10 text-primary ring-primary/25",
};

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
  /** Chip colour: `primary` for messages that must be said, `block` for names to keep out. */
  tone?: ChipTone;
  /** A line under the field, such as where the values came from. */
  note?: ReactNode;
}

/** Removable chips with a field that adds one on Enter (and on comma, unless turned off). */
export function ChipInput({
  label,
  values,
  onChange,
  placeholder = "Add…",
  normalize,
  invalidHint,
  commaSeparates = true,
  disabled = false,
  tone = "muted",
  note,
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
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter" || (commaSeparates && event.key === ",")) {
      event.preventDefault();
      commit();
    }
  }

  return (
    <fieldset disabled={disabled} className="flex min-w-0 flex-col gap-2">
      <legend className="mb-2 text-xs font-medium text-muted-foreground">{label}</legend>
      <div
        className={cn(
          "flex min-h-10 flex-wrap items-center gap-1.5 rounded-lg border border-input bg-input/20 p-1.5",
          invalid && "border-destructive",
          disabled && "opacity-50",
        )}
      >
        {values.length > 0 ? (
          <ul className="contents">
            {values.map((value) => (
              <li
                key={value}
                className={cn(
                  "inline-flex max-w-full items-center gap-1 rounded-md py-1 pr-1 pl-2 text-sm ring-1",
                  TONE[tone],
                )}
              >
                <span className="min-w-0 break-words">{value}</span>
                <button
                  type="button"
                  aria-label={`Remove ${value}`}
                  onClick={() => onChange(removeChip(values, value))}
                  className="shrink-0 rounded p-0.5 opacity-60 hover:bg-foreground/10 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:pointer-events-none"
                >
                  <X aria-hidden className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <span className="flex min-w-32 flex-1 items-center">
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
            className="h-7 w-full bg-transparent px-1.5 text-sm outline-none placeholder:text-muted-foreground/60"
          />
          {draft ? (
            <button
              type="button"
              // Keeps the field focused, so its blur does not add the chip before this click does.
              onMouseDown={(event) => event.preventDefault()}
              onClick={commit}
              className="rounded p-1 text-primary hover:bg-primary/10"
              aria-label={`Add "${draft}"`}
            >
              <Plus aria-hidden className="size-3.5" />
            </button>
          ) : null}
        </span>
      </div>
      {invalid && invalidHint ? (
        <p id={hintId} className="text-xs text-destructive">
          {invalidHint}
        </p>
      ) : null}
      {note ? <p className="text-xs text-muted-foreground">{note}</p> : null}
    </fieldset>
  );
}
