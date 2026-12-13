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
import { cn } from "@/lib/utils";

/** How long the search waits after the last key before it updates the URL. */
export const SEARCH_DELAY_MS = 250;

const CONTROL =
  "h-9 rounded-lg border border-input bg-card px-3 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none";

/**
 * The creators page's toolbar (#131 Part D). Every control writes the URL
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
  const searchId = useId();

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
    <div className="flex flex-col gap-3" aria-busy={pending || undefined}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <label htmlFor={searchId} className="sr-only">
            Search creators
          </label>
          <Search
            aria-hidden
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <input
            id={searchId}
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Search a name"
            className={cn(CONTROL, "w-full bg-transparent pr-3 pl-9 placeholder:text-muted-foreground")}
          />
        </div>

        <Select
          label="Platform"
          value={filters.platform ?? ""}
          onChange={(v) => set({ platform: PLATFORMS.find((p) => p === v) ?? null })}
        >
          <option value="">All platforms</option>
          {PLATFORMS.map((p) => (
            <option key={p} value={p}>
              {PLATFORM_NAME[p]}
            </option>
          ))}
        </Select>

        <Select
          label="Agency"
          value={filters.agency === null ? "" : String(filters.agency)}
          disabled={agencies.length === 0 && filters.agency === null}
          onChange={(v) => set({ agency: v === "" ? null : Number(v) })}
        >
          <option value="">All agencies</option>
          {filters.agency !== null && !agencies.some((a) => a.id === filters.agency) && (
            <option value={String(filters.agency)}>Agency {filters.agency}</option>
          )}
          {agencies.map((a) => (
            <option key={a.id} value={String(a.id)}>
              {a.name}
            </option>
          ))}
        </Select>

        <Select
          label="List"
          value={filters.list ?? ""}
          onChange={(v) => set({ list: LISTS.find((l) => l === v) ?? null })}
        >
          <option value="">Roster and market creators</option>
          {LISTS.map((l) => (
            <option key={l} value={l}>
              {LIST_NAME[l]}
            </option>
          ))}
        </Select>

        <Select
          label="Price tier"
          value={filters.tier ?? ""}
          onChange={(v) => set({ tier: PRICE_TIERS.find((t) => t === v) ?? null })}
        >
          <option value="">All price tiers</option>
          {PRICE_TIERS.map((t) => (
            <option key={t} value={t}>
              {TIER_NAME[t]}
            </option>
          ))}
        </Select>

        <Select
          label="Audience"
          value={filters.age ?? ""}
          onChange={(v) => set({ age: FILTER_AGE_BANDS.find((b) => b === v) ?? null })}
        >
          <option value="">All audiences</option>
          {FILTER_AGE_BANDS.map((b) => (
            <option key={b} value={b}>
              Mostly {b}
            </option>
          ))}
        </Select>

        <label className="inline-flex h-9 items-center gap-2 rounded-lg border border-input bg-card px-3 text-sm">
          <input
            type="checkbox"
            checked={filters.cooldown}
            onChange={(event) => set({ cooldown: event.target.checked })}
            className="size-4 accent-primary"
          />
          Active cooldown
        </label>

        <Select
          label="Sort"
          value={filters.sort ?? ""}
          onChange={(v) => set({ sort: SORTS.find((s) => s === v) ?? null })}
          className="sm:ml-auto"
        >
          <option value="">Roster first, by name</option>
          {SORTS.map((s) => (
            <option key={s} value={s}>
              {SORT_NAME[s]}, highest first
            </option>
          ))}
        </Select>
      </div>

      <div className="flex items-center gap-3 text-sm text-muted-foreground">
        <p role="status" className="tabular-nums">
          {shown} {shown === 1 ? "creator" : "creators"} of {total}
        </p>
        {hasFilters(filters) && (
          <button
            type="button"
            onClick={clear}
            className="rounded-md font-medium text-foreground underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            Clear filters
          </button>
        )}
      </div>
      {noteLines(notes).map((line) => (
        <p key={line} className="text-sm text-muted-foreground">
          {line}
        </p>
      ))}
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  disabled,
  className,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className={cn(CONTROL, value === "" && "text-muted-foreground", "disabled:opacity-50")}
      >
        {children}
      </select>
    </div>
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
