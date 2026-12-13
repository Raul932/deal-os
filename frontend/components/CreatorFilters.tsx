"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState, useTransition, type ReactNode } from "react";

import {
  creatorsHref,
  FILTER_AGE_BANDS,
  hasFilters,
  LIST_NAME,
  LISTS,
  NO_NOTES,
  PLATFORM_NAME,
  PLATFORMS,
  PRICE_TIERS,
  SORT_NAME,
  SORTS,
  TIER_NAME,
  type Agency,
  type FilterNotes,
  type CreatorFilters as Filters,
} from "@/lib/creator-filters";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

/** How long the search waits after the last key before it updates the URL. */
export const SEARCH_DELAY_MS = 250;

const PILL = "flex items-center gap-1.5 rounded-lg bg-muted px-2.5 py-1.5 text-sm";

/**
 * The creators page's toolbar (#131 Part D), as v0's row of grey filter pills. Every control writes the URL
 * (`router.replace`), and the server lists the creators that match it, so a reload or a
 * shared link shows the same list.
 */
export function CreatorFilters({
  filters,
  agencies,
  shown,
  total,
  notes = NO_NOTES,
}: {
  filters: Filters;
  agencies: Agency[];
  shown: number;
  total: number;
  notes?: FilterNotes;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  // The search box keeps what is typed; the URL follows 250 ms after typing stops. `sent` is
  // the search this box last wrote, `seen` the URL's last one: a URL search that is neither
  // (Clear filters, the back button) replaces what is in the box.
  const [text, setText] = useState(filters.q);
  const [sent, setSent] = useState(filters.q);
  const [seen, setSeen] = useState(filters.q);
  if (filters.q !== seen) {
    setSeen(filters.q);
    if (filters.q !== sent) {
      setText(filters.q);
      setSent(filters.q);
    }
  }

  function go(next: Filters) {
    startTransition(() => router.replace(creatorsHref(next), { scroll: false }));
  }

  useEffect(() => {
    const q = text.trim();
    // Nothing to write: the URL has it, or this box already sent it (or cleared it).
    if (q === filters.q || q === sent) return;
    const timer = setTimeout(() => {
      setSent(q);
      startTransition(() => router.replace(creatorsHref({ ...filters, q }), { scroll: false }));
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, sent, filters, router]);

  function set(patch: Partial<Filters>) {
    const q = text.trim();
    setSent(q);
    go({ ...filters, q, ...patch });
  }

  function clear() {
    setText("");
    setSent("");
    startTransition(() => router.replace("/creators", { scroll: false }));
  }

  return (
    <div className="flex flex-col gap-2" aria-busy={pending || undefined}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-60 flex-1">
          <Search
            aria-hidden
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Search a name"
            aria-label="Search creators"
            className="pl-9"
          />
        </div>

        <Filter
          label="Platform"
          value={filters.platform ?? ""}
          onChange={(v) => set({ platform: PLATFORMS.find((p) => p === v) ?? null })}
        >
          <Option value="">All</Option>
          {PLATFORMS.map((p) => (
            <Option key={p} value={p}>
              {PLATFORM_NAME[p]}
            </Option>
          ))}
        </Filter>

        <Filter
          label="Agency"
          value={filters.agency === null ? "" : String(filters.agency)}
          disabled={agencies.length === 0 && filters.agency === null}
          onChange={(v) => set({ agency: v === "" ? null : Number(v) })}
        >
          <Option value="">All</Option>
          {filters.agency !== null && !agencies.some((a) => a.id === filters.agency) && (
            <Option value={String(filters.agency)}>Agency {filters.agency}</Option>
          )}
          {agencies.map((a) => (
            <Option key={a.id} value={String(a.id)}>
              {a.name}
            </Option>
          ))}
        </Filter>

        <Filter
          label="List"
          value={filters.list ?? ""}
          onChange={(v) => set({ list: LISTS.find((l) => l === v) ?? null })}
        >
          <Option value="">All</Option>
          {LISTS.map((l) => (
            <Option key={l} value={l}>
              {LIST_NAME[l]}
            </Option>
          ))}
        </Filter>

        <Filter
          label="Price tier"
          value={filters.tier ?? ""}
          onChange={(v) => set({ tier: PRICE_TIERS.find((t) => t === v) ?? null })}
        >
          <Option value="">All</Option>
          {PRICE_TIERS.map((t) => (
            <Option key={t} value={t}>
              {TIER_NAME[t]}
            </Option>
          ))}
        </Filter>

        <Filter
          label="Audience"
          value={filters.age ?? ""}
          onChange={(v) => set({ age: FILTER_AGE_BANDS.find((b) => b === v) ?? null })}
        >
          <Option value="">All</Option>
          {FILTER_AGE_BANDS.map((b) => (
            <Option key={b} value={b}>
              Mostly {b}
            </Option>
          ))}
        </Filter>

        <label className={cn(PILL, "cursor-pointer")}>
          <input
            type="checkbox"
            checked={filters.cooldown}
            onChange={(event) => set({ cooldown: event.target.checked })}
            className="size-3.5 accent-primary"
          />
          <span className="text-muted-foreground">Active cooldown</span>
        </label>

        <Filter
          label="Sort"
          value={filters.sort ?? ""}
          onChange={(v) => set({ sort: SORTS.find((s) => s === v) ?? null })}
        >
          <Option value="">Roster first</Option>
          {SORTS.map((s) => (
            <Option key={s} value={s}>
              {SORT_NAME[s]}
            </Option>
          ))}
        </Filter>

        <span role="status" className="num text-sm text-muted-foreground">
          {shown} {shown === 1 ? "creator" : "creators"} of {total}
        </span>
        {hasFilters(filters) && (
          <Button size="sm" variant="ghost" onClick={clear}>
            Clear filters
          </Button>
        )}
      </div>
      {noteLines(notes).map((line) => (
        <p key={line} className="text-xs text-muted-foreground">
          {line}
        </p>
      ))}
    </div>
  );
}

/** v0's grey "Label ▾" pill: the visible label names the select. */
function Filter({
  label,
  value,
  onChange,
  disabled,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className={cn(PILL, disabled && "opacity-50")}>
      <label htmlFor={id} className="text-muted-foreground">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className="bg-transparent outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed"
      >
        {children}
      </select>
    </div>
  );
}

function Option({ value, children }: { value: string; children: ReactNode }) {
  return (
    <option value={value} className="bg-popover">
      {children}
    </option>
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** The lines under the count: what the tier and audience filters hide or only estimate. */
function noteLines({ noTier, noAge, estimated }: FilterNotes): string[] {
  const lines: string[] = [];
  if (noTier > 0) lines.push(`${plural(noTier, "creator", "creators")} without a tier hidden (no views yet)`);
  if (noAge > 0) lines.push(`${plural(noAge, "creator", "creators")} without an audience age hidden`);
  if (estimated > 0) lines.push(`${estimated} of the listed ${estimated === 1 ? "rests" : "rest"} on an estimated audience`);
  return lines;
}
