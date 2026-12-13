"use client";

import { Archive, ArchiveRestore, ChevronDown, FileText, Radio, RotateCcw, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Meter, SectionTitle } from "@/components/bits";
import { REACH_LABEL } from "@/components/offer/ReachFigures";
import { api, unwrap } from "@/lib/api";
import { categoryLabel } from "@/lib/creator-pricing";
import { formatViews, loadErrorMessage } from "@/lib/creators";
import {
  STATUSES,
  STATUS_LABEL,
  budgetShare,
  filterDeals,
  formatBuilt,
  type DealFilter,
  type OfferSummary,
} from "@/lib/deals";
import { formatEur, toCents } from "@/lib/pricing";
import { cn } from "@/lib/utils";
import { StatusPill } from "./StatusPill";

type Chip = DealFilter | "archived";

// The built time depends on the browser's clock and time zone: the server renders no time,
// and the browser fills it in after hydration, so the two never disagree.
let firstSeen: number | null = null;
const noSubscribe = () => () => {};
const browserNow = () => (firstSeen ??= Date.now());
const serverNow = () => null;
function useNow(): Date | null {
  const now = useSyncExternalStore(noSubscribe, browserNow, serverNow);
  return now === null ? null : new Date(now);
}

const CHIPS: { key: Chip; label: string }[] = [
  { key: "all", label: "All" },
  ...STATUSES.map((status) => ({ key: status, label: STATUS_LABEL[status] })),
  { key: "archived", label: "Archived" },
];

/** The organization's deals, as v0's deals list: status chips, a brand search, one row per brief. */
export function DealHistoryList({ deals }: { deals: OfferSummary[] }) {
  const router = useRouter();
  const searchId = useId();
  const [chip, setChip] = useState<Chip>("all");
  const [query, setQuery] = useState("");
  // Rows archived here, hidden until the server list catches up.
  const [hidden, setHidden] = useState<ReadonlySet<number>>(new Set());
  // Loaded on the first press of the Archived chip.
  const [archived, setArchived] = useState<OfferSummary[] | null>(null);
  const [loadingArchived, setLoadingArchived] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow();
  const abortRef = useRef<AbortController | null>(null);

  // The page stays alive while hidden (Activity): leaving it aborts the requests and drops the
  // cached archived list, the errors and the chip, so coming back shows a fresh list.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      abortRef.current = null;
      setChip("all");
      setArchived(null);
      setLoadingArchived(false);
      setBusy(null);
      setError(null);
    },
    [],
  );

  const live = deals.filter((deal) => !hidden.has(deal.id));
  const archivedView = chip === "archived";
  const rows = archivedView ? filterDeals(archived ?? [], "all", query) : filterDeals(live, chip, query);

  /** Loads the archived list, replacing the cached one. */
  async function loadArchived(signal: AbortSignal) {
    setLoadingArchived(true);
    setError(null);
    try {
      setArchived(await unwrap(api.GET("/api/offers", { params: { query: { archived: true } }, signal })));
    } catch (failure) {
      if (signal.aborted) return;
      setError(loadErrorMessage(failure));
    } finally {
      if (!signal.aborted) setLoadingArchived(false);
    }
  }

  function newRequest(): AbortSignal {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    return controller.signal;
  }

  async function showArchived() {
    setChip("archived");
    if (archived !== null || loadingArchived) return;
    await loadArchived(newRequest());
  }

  async function setArchivedFlag(deal: OfferSummary, flag: boolean) {
    const signal = newRequest();
    setBusy(deal.id);
    setError(null);
    try {
      await unwrap(
        api.PATCH("/api/offers/{offer_id}", {
          params: { path: { offer_id: deal.id } },
          body: { archived: flag },
          signal,
        }),
      );
      if (flag) {
        setHidden((current) => new Set(current).add(deal.id));
      } else {
        // The restored deal is live again: take it out of `hidden`.
        setHidden((current) => {
          const next = new Set(current);
          next.delete(deal.id);
          return next;
        });
      }
      // The archived list changed (a restore may bring back sibling runs too): reload it.
      setArchived(null);
      // The server list (and the earlier runs folded under it) follow on the next render.
      router.refresh();
      if (!flag) await loadArchived(signal);
    } catch (failure) {
      if (signal.aborted) return;
      setError(loadErrorMessage(failure));
    } finally {
      if (!signal.aborted) setBusy(null);
    }
  }

  let empty: string | null = null;
  if (rows.length === 0) {
    if (archivedView && !query) empty = "No archived deals.";
    else if (!archivedView && live.length === 0 && !query) empty = "No deals yet. Paste a brief above to build the first offer.";
    else empty = "No deal matches. Clear the search or pick another status.";
  }

  return (
    <section className="flex flex-col gap-4" aria-labelledby="deals-heading">
      <SectionTitle count={rows.length}>
        <span id="deals-heading">Deals</span>
      </SectionTitle>
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1">
          {CHIPS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-pressed={chip === key}
              onClick={() => (key === "archived" ? void showArchived() : setChip(key))}
              className={cn(
                "rounded-full px-3 py-1.5 text-sm transition focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none",
                chip === key
                  ? "bg-foreground text-background"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="relative flex items-center md:w-64">
          <label htmlFor={searchId} className="sr-only">
            Search by brand
          </label>
          <Search className="pointer-events-none absolute left-3 size-4 text-muted-foreground" aria-hidden />
          <input
            id={searchId}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search brand"
            className="h-9 w-full rounded-lg border border-input bg-input/20 pr-3 pl-9 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
          />
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      {archivedView && loadingArchived ? (
        <p
          aria-busy="true"
          className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground"
        >
          Loading archived deals…
        </p>
      ) : archivedView && archived === null ? null : empty ? (
        <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul
          aria-label="Deals"
          className="flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card"
        >
          {rows.map((deal, i) => (
            <DealRow
              key={deal.id}
              deal={deal}
              index={i}
              now={now}
              archivedView={archivedView}
              busy={busy === deal.id}
              onRunAgain={() => router.push(`/deal-room?from=${deal.id}`)}
              onArchive={(flag) => void setArchivedFlag(deal, flag)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

interface DealRowProps {
  deal: OfferSummary;
  index: number;
  now: Date | null;
  archivedView: boolean;
  busy: boolean;
  onRunAgain: () => void;
  onArchive: (archived: boolean) => void;
}

const ICON_BUTTON =
  "rounded-lg p-2 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50";

function DealRow({ deal, index, now, archivedView, busy, onRunAgain, onArchive }: DealRowProps) {
  const [open, setOpen] = useState(false);
  const runsId = useId();
  const runs = deal.earlier_runs;
  const views = deal.projected_views ?? 0;
  const cpm = deal.cpm_eur ?? null;

  return (
    <li
      aria-busy={busy || undefined}
      className={cn(
        "grid animate-rise grid-cols-1 gap-4 p-4 transition hover:bg-surface-2/60 md:grid-cols-[1.4fr_1fr_1fr_auto] md:items-center",
        busy && "opacity-60",
      )}
      style={{ animationDelay: `${index * 50}ms` }}
    >
      <div className="flex min-w-0 items-center gap-3">
        <span
          aria-hidden
          className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-surface-2 text-sm font-semibold ring-1 ring-border"
        >
          {deal.brand.slice(0, 2)}
        </span>
        <div className="flex min-w-0 flex-col">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Link href={`/offers/${deal.id}`} className="max-w-full truncate font-medium hover:underline">
              {deal.brand}
            </Link>
            <span className="num text-xs text-muted-foreground">#{deal.id}</span>
            <StatusPill status={archivedView ? "archived" : deal.status} />
          </div>
          <span className="text-xs text-muted-foreground">
            {categoryLabel(deal.category)} ·{" "}
            <span className="inline-flex items-center gap-1">
              {deal.source === "radar" ? (
                <Radio className="size-3" aria-hidden />
              ) : (
                <FileText className="size-3" aria-hidden />
              )}
              {deal.source === "radar" ? "Radar" : "Brief"}
            </span>
            {now ? (
              <>
                {" "}
                · <time dateTime={deal.created_at}>{formatBuilt(deal.created_at, now)}</time>
              </>
            ) : null}
          </span>
          {runs.length > 0 ? (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={runsId}
              onClick={() => setOpen((value) => !value)}
              className="mt-1 inline-flex w-fit items-center gap-1 text-xs text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {runs.length === 1 ? "1 earlier run" : `${runs.length} earlier runs`}
              <ChevronDown aria-hidden className={cn("size-3.5 transition-transform", open && "rotate-180")} />
            </button>
          ) : null}
        </div>
      </div>

      <BudgetCell total={deal.total_eur} budget={deal.budget_eur} />

      <div className="num flex flex-col gap-0.5 text-xs">
        <span title={REACH_LABEL}>
          {formatViews(views)} views · {cpm === null ? "no CPM" : `${formatEur(toCents(cpm))} CPM`}
        </span>
        <span className="text-muted-foreground">
          {deal.included_count} in ·{" "}
          <span className={deal.blocked_count > 0 ? "text-block" : undefined}>{deal.blocked_count} blocked</span>
        </span>
      </div>

      <div className="flex items-center gap-1">
        <Link
          href={`/offers/${deal.id}`}
          className="rounded-lg bg-surface-2 px-3 py-1.5 text-sm font-medium ring-1 ring-border hover:bg-muted"
        >
          Open
        </Link>
        <button
          type="button"
          onClick={onRunAgain}
          disabled={busy}
          className={ICON_BUTTON}
          aria-label="Edit brief and run again"
          title="Edit brief and run again"
        >
          <RotateCcw className="size-4" aria-hidden />
        </button>
        {archivedView ? (
          <button
            type="button"
            onClick={() => onArchive(false)}
            disabled={busy}
            className={ICON_BUTTON}
            aria-label="Restore"
            title="Restore"
          >
            <ArchiveRestore className="size-4" aria-hidden />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onArchive(true)}
            disabled={busy}
            className={ICON_BUTTON}
            aria-label="Archive"
            title="Archive"
          >
            <Archive className="size-4" aria-hidden />
          </button>
        )}
      </div>

      {runs.length > 0 ? (
        <ul
          id={runsId}
          hidden={!open}
          aria-label={`Earlier runs of ${deal.brand}`}
          className="flex flex-col gap-1 rounded-lg bg-muted/30 px-3 py-2 md:col-span-4"
        >
          {runs.map((run) => (
            <li key={run.id} className="flex items-center gap-3 text-xs text-muted-foreground">
              <Link href={`/offers/${run.id}`} className="num font-medium text-foreground hover:underline">
                #{run.id}
              </Link>
              <time dateTime={run.created_at}>{now ? formatBuilt(run.created_at, now) : null}</time>
              <span className="num">{formatEur(toCents(run.total_eur))}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/** The total, "of €budget" or "budget unknown", and the budget meter (red when over budget). */
function BudgetCell({ total, budget }: { total: number; budget: number | null | undefined }) {
  const share = budgetShare(total, budget);
  const over = budget != null && share !== null && total > budget;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="num flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{formatEur(toCents(total))}</span>
        <span className="text-xs text-muted-foreground">
          {share !== null && budget != null ? `of ${formatEur(toCents(budget))}` : "budget unknown"}
        </span>
      </div>
      {share !== null && budget != null ? (
        <div
          role="meter"
          aria-label={`${formatEur(toCents(total))} of a ${formatEur(toCents(budget))} budget`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
          data-state={over ? "over" : "within"}
        >
          <Meter value={share * 100} tone={over ? "block" : "primary"} />
        </div>
      ) : (
        <Meter value={0} />
      )}
    </div>
  );
}
