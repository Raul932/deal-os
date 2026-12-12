"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { CreatorAvatar } from "@/components/CreatorAvatar";
import { formatViews, type CreatorSummary } from "@/lib/creators";
import { cn } from "@/lib/utils";

/** Case and accents ignored: "selly" finds "Sélly". */
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

type Option = { id: number | null; name: string; detail?: string; creator?: CreatorSummary };

/**
 * Picks one roster creator (#116). The button shows the creator, or `label` when none is picked;
 * it opens a popup with "Search the roster" and the matching creators with their median views,
 * plus "Remove from cast" when one is set. Arrows move, Enter picks, Escape closes and returns
 * focus to the button. A plain listbox popover: a menu's typeahead would eat the typing.
 */
export function CastPicker({
  label,
  roster,
  value,
  onPick,
  disabled = false,
}: {
  label: string;
  roster: readonly CreatorSummary[];
  value: number | null;
  onPick: (id: number | null) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const button = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const listId = useId();
  const optionId = useId();

  const picked = roster.find((c) => c.id === value) ?? null;
  const q = fold(query.trim());
  const options: Option[] = roster
    .filter((c) => fold(c.name).includes(q))
    .map((c) => ({ id: c.id, name: c.name, detail: `${formatViews(c.median_views_10)} median views`, creator: c }));
  if (value !== null) options.push({ id: null, name: "Remove from cast" });

  // A click anywhere else closes the popup.
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  function close() {
    setOpen(false);
    button.current?.focus();
  }

  function pick(option: Option | undefined) {
    if (!option) return;
    close();
    if (option.id !== value) onPick(option.id);
  }

  function onKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => Math.min(i + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(options[active]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  }

  return (
    <div ref={root} className="relative">
      <button
        ref={button}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => {
          setQuery("");
          setActive(0);
          setOpen((o) => !o);
        }}
        className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-border bg-background px-3 text-sm font-medium outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
      >
        {picked ? (
          <>
            <CreatorAvatar name={picked.name} src={picked.avatar_url} size="sm" />
            {picked.name}
          </>
        ) : (
          <span className="text-muted-foreground">{label}</span>
        )}
        <ChevronDown aria-hidden className="size-4 text-muted-foreground" />
      </button>
      {open ? (
        <div className="absolute left-0 z-30 mt-1 flex w-72 flex-col gap-1 rounded-lg bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10">
          <input
            autoFocus
            role="combobox"
            aria-label="Search the roster"
            aria-expanded
            aria-controls={listId}
            aria-activedescendant={options[active] ? `${optionId}-${active}` : undefined}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={onKey}
            placeholder="Search the roster"
            className="h-10 rounded-md border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring"
          />
          <ul id={listId} role="listbox" aria-label={label} className="max-h-64 overflow-y-auto">
            {options.length === 0 ? (
              <li className="px-2.5 py-2 text-sm text-muted-foreground">No creator of the roster matches</li>
            ) : null}
            {options.map((option, i) => (
              <li
                key={option.id ?? "remove"}
                id={`${optionId}-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(i)}
                onClick={() => pick(option)}
                className={cn(
                  "flex min-h-11 cursor-default items-center gap-2 rounded-md px-2.5 text-sm",
                  i === active && "bg-muted",
                  option.id === null && "text-destructive",
                )}
              >
                {option.creator ? <CreatorAvatar name={option.name} src={option.creator.avatar_url} size="sm" /> : null}
                <span className="min-w-0 flex-1 truncate">{option.name}</span>
                {option.detail ? <span className="text-xs text-muted-foreground tabular-nums">{option.detail}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
