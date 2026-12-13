"use client";

import { Archive, ChevronDown, ExternalLink, MoreHorizontal, RotateCcw, Search, Undo2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { REACH_LABEL } from "@/components/offer/ReachFigures";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api, unwrap } from "@/lib/api";
import { categoryLabel } from "@/lib/creator-pricing";
import { formatViews, loadErrorMessage } from "@/lib/creators";
import {
  STATUSES,
  STATUS_LABEL,
  budgetShare,
  filterDeals,
  formatBuilt,
  statusCounts,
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

/** The organization's deals: status chips, a brand search, and one row per brief. */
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
  const counts = statusCounts(live);
  const rows =
    chip === "archived" ? filterDeals(archived ?? [], "all", query) : filterDeals(live, chip, query);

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

  const chips: { key: Chip; label: string }[] = [
    { key: "all", label: `All ${counts.all}` },
    ...STATUSES.map((status) => ({ key: status, label: `${STATUS_LABEL[status]} ${counts[status]}` })),
    { key: "archived", label: archived === null ? "Archived" : `Archived ${archived.length}` },
  ];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
          {chips.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-pressed={chip === key}
              onClick={() => (key === "archived" ? void showArchived() : setChip(key))}
              className={cn(
                "min-h-9 rounded-full border px-3.5 text-sm font-medium tabular-nums transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                chip === key
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-border text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="relative ml-auto w-full sm:w-64">
          <label htmlFor={searchId} className="sr-only">
            Search a brand
          </label>
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            id={searchId}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search a brand"
            className="h-9 w-full rounded-lg border border-input bg-transparent pr-3 pl-9 text-sm placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          />
        </div>
      </div>

      {error ? <ErrorNote message={error} /> : null}

      {chip === "archived" && loadingArchived ? (
        <p aria-busy="true" className="text-sm text-muted-foreground">
          Loading archived deals…
        </p>
      ) : chip === "archived" && archived === null ? null : rows.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
          {chip === "archived" && !query
            ? "No archived deals."
            : chip !== "archived" && live.length === 0 && !query
              ? "No deals yet. Paste a brief above to build the first offer."
              : "No deal matches. Clear the search or pick another status."}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full min-w-[62rem] text-sm">
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">Deal</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Status</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Total</th>
                <th scope="col" title={REACH_LABEL} className="px-4 py-2.5 font-medium">
                  Reach
                </th>
                <th scope="col" className="px-4 py-2.5 font-medium">Creators</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Source</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Built</th>
                <th scope="col" className="w-12 px-2 py-2.5">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((deal) => (
                <DealRow
                  key={deal.id}
                  deal={deal}
                  now={now}
                  archivedView={chip === "archived"}
                  busy={busy === deal.id}
                  onOpen={() => router.push(`/offers/${deal.id}`)}
                  onRunAgain={() => router.push(`/deal-room?from=${deal.id}`)}
                  onArchive={(flag) => void setArchivedFlag(deal, flag)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

interface DealRowProps {
  deal: OfferSummary;
  now: Date | null;
  archivedView: boolean;
  busy: boolean;
  onOpen: () => void;
  onRunAgain: () => void;
  onArchive: (archived: boolean) => void;
}

function DealRow({ deal, now, archivedView, busy, onOpen, onRunAgain, onArchive }: DealRowProps) {
  const [open, setOpen] = useState(false);
  const runsId = useId();
  const runs = deal.earlier_runs;

  return (
    <Fragment>
      <tr aria-busy={busy || undefined} className={cn("align-top", busy && "opacity-60")}>
        <td className="px-4 py-3">
          <Link href={`/offers/${deal.id}`} className="font-medium text-foreground hover:underline">
            {deal.brand}
          </Link>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {categoryLabel(deal.category)} · #{deal.id}
          </p>
          {runs.length > 0 ? (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={runsId}
              onClick={() => setOpen((value) => !value)}
              className="mt-1.5 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <ChevronDown aria-hidden className={cn("size-3.5 transition-transform", open && "rotate-180")} />
              {runs.length === 1 ? "1 earlier run" : `${runs.length} earlier runs`}
            </button>
          ) : null}
        </td>
        <td className="px-4 py-3">
          <StatusPill status={deal.status} />
        </td>
        <td className="px-4 py-3">
          <BudgetCell total={deal.total_eur} budget={deal.budget_eur} />
        </td>
        <td className="px-4 py-3 whitespace-nowrap tabular-nums">
          <ReachCell views={deal.projected_views ?? 0} cpmEur={deal.cpm_eur ?? null} />
        </td>
        <td className="px-4 py-3 tabular-nums">
          {deal.included_count} in
          {deal.blocked_count > 0 ? (
            <span className="text-muted-foreground"> · {deal.blocked_count} blocked</span>
          ) : null}
        </td>
        <td className="px-4 py-3 text-muted-foreground">{deal.source === "radar" ? "Radar" : "Brief"}</td>
        <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
          <time dateTime={deal.created_at}>{now ? formatBuilt(deal.created_at, now) : null}</time>
        </td>
        <td className="px-2 py-2">
          <DropdownMenu>
            <DropdownMenuTrigger
              aria-label={`Actions for ${deal.brand} #${deal.id}`}
              disabled={busy}
              className="inline-flex size-9 items-center justify-center rounded-lg text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              <MoreHorizontal aria-hidden className="size-4" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuItem className="min-h-10" onClick={onOpen}>
                <ExternalLink aria-hidden />
                Open
              </DropdownMenuItem>
              <DropdownMenuItem className="min-h-10" onClick={onRunAgain}>
                <RotateCcw aria-hidden />
                Edit brief and run again
              </DropdownMenuItem>
              {archivedView ? (
                <DropdownMenuItem className="min-h-10" onClick={() => onArchive(false)}>
                  <Undo2 aria-hidden />
                  Restore
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem className="min-h-10" onClick={() => onArchive(true)}>
                  <Archive aria-hidden />
                  Archive
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </td>
      </tr>
      {runs.length > 0 ? (
        <tr id={runsId} hidden={!open} className="bg-muted/20">
          <td colSpan={8} className="px-4 py-2">
            <ul aria-label={`Earlier runs of ${deal.brand}`} className="flex flex-col gap-1 pl-5">
              {runs.map((run) => (
                <li key={run.id} className="flex items-center gap-3 text-xs text-muted-foreground">
                  <Link href={`/offers/${run.id}`} className="font-medium text-foreground hover:underline">
                    #{run.id}
                  </Link>
                  <time dateTime={run.created_at}>{now ? formatBuilt(run.created_at, now) : null}</time>
                  <span className="tabular-nums">{formatEur(toCents(run.total_eur))}</span>
                </li>
              ))}
            </ul>
          </td>
        </tr>
      ) : null}
    </Fragment>
  );
}

/**
 * The deal's projected views and offer CPM (#131), as the backend computed them for the saved
 * offer: "140K views" over "€27.86 CPM"; "0 views" and "no CPM" with no included creator.
 */
function ReachCell({ views, cpmEur }: { views: number; cpmEur: number | null }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="font-medium">{formatViews(views)} views</span>
      <span className="text-xs text-muted-foreground">
        {cpmEur === null ? "no CPM" : `${formatEur(toCents(cpmEur))} CPM`}
      </span>
    </div>
  );
}

function BudgetCell({ total, budget }: { total: number; budget: number | null | undefined }) {
  const share = budgetShare(total, budget);
  const over = budget != null && share !== null && total > budget;
  return (
    <div className="flex min-w-36 flex-col gap-1.5">
      <span className="font-medium tabular-nums">{formatEur(toCents(total))}</span>
      {share !== null && budget != null ? (
        <>
          <div
            role="meter"
            aria-label={`${formatEur(toCents(total))} of a ${formatEur(toCents(budget))} budget`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(share * 100)}
            data-state={over ? "over" : "within"}
            className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
          >
            <div
              className={cn("h-full rounded-full", over ? "bg-severity-hard" : "bg-primary")}
              style={{ width: `${share * 100}%` }}
            />
          </div>
          <span className="text-xs text-muted-foreground tabular-nums">of {formatEur(toCents(budget))}</span>
        </>
      ) : null}
    </div>
  );
}
