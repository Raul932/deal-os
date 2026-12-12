"use client";

import { CircleAlert, CircleCheck, Loader2, MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import { useProductionRuns } from "@/lib/production-runs";
import { rowText, timeAgo, type ProductionSummary } from "@/lib/script-runs";
import { cn } from "@/lib/utils";

export const HELD_REASON = "A slot of this script is published, reserved or sold";

const resultsHref = (id: number) => `/script-to-sponsors/${id}`;

/**
 * "Your scripts" (#116): every script of the organization with the state of its analysis. The
 * rows follow the console's run tracker; until its first read arrives, the server's `initial`
 * list is shown. Analyzing rows show their step, ready rows open the results, failed rows say why
 * and offer Retry. A finished script can be removed, unless one of its slots is held.
 */
export function ScriptList({ initial }: { initial: ProductionSummary[] }) {
  const { productions, loaded, refresh } = useProductionRuns();
  const rows = loaded ? productions : initial;
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<ProductionSummary | null>(null);
  const [pending, setPending] = useState<number | null>(null);

  async function act(id: number, request: () => Promise<unknown>) {
    if (pending !== null) return;
    setPending(id);
    setError(null);
    try {
      await request();
      await refresh();
      return true;
    } catch (err) {
      setError(briefErrorMessage(err));
      return false;
    } finally {
      setPending(null);
    }
  }

  const retry = (p: ProductionSummary) =>
    act(p.id, () =>
      unwrap(api.POST("/api/productions/{production_id}/analyze", { params: { path: { production_id: p.id } } })),
    );

  async function remove(p: ProductionSummary) {
    const done = await act(p.id, () =>
      unwrap(api.DELETE("/api/productions/{production_id}", { params: { path: { production_id: p.id } } })),
    );
    if (done) setRemoving(null);
  }

  return (
    <section aria-labelledby="your-scripts" className="flex max-w-3xl flex-col gap-3">
      <h2 id="your-scripts" className="text-lg font-semibold tracking-tight">
        Your scripts
      </h2>
      {error ? <ErrorNote message={error} /> : null}
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No scripts yet. Drop one above.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-xl border border-border">
          {rows.map((p) => (
            <ScriptRow
              key={p.id}
              production={p}
              busy={pending === p.id}
              onRetry={() => void retry(p)}
              onRemove={() => setRemoving(p)}
            />
          ))}
        </ul>
      )}
      <Dialog open={removing !== null} onOpenChange={(open) => !open && setRemoving(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Remove {removing?.title}?</DialogTitle>
            <DialogDescription>Its slots are deleted too.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" />}>Cancel</DialogClose>
            <Button
              variant="destructive"
              className="min-h-11 px-4"
              disabled={pending !== null}
              onClick={() => removing && void remove(removing)}
            >
              Remove
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}

function ScriptRow({
  production: p,
  busy,
  onRetry,
  onRemove,
}: {
  production: ProductionSummary;
  busy: boolean;
  onRetry: () => void;
  onRemove: () => void;
}) {
  const analyzing = p.status === "analyzing";
  const failed = p.status === "failed";
  const progress = analyzing && p.step_number ? Math.min(1, p.step_number / p.step_count) : 0;
  return (
    <li className="relative flex items-center gap-3 px-4 py-3">
      {analyzing ? (
        <Loader2
          role="img"
          aria-label="Analyzing"
          className="size-5 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none"
        />
      ) : failed ? (
        <CircleAlert role="img" aria-label="Failed" className="size-5 shrink-0 text-destructive" />
      ) : (
        <CircleCheck role="img" aria-label="Ready" className="size-5 shrink-0 text-primary" />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        {analyzing ? (
          <p className="truncate text-sm font-medium">{p.title}</p>
        ) : (
          <Link href={resultsHref(p.id)} className="truncate text-sm font-medium hover:underline">
            {p.title}
          </Link>
        )}
        <p className={cn("truncate text-sm", failed ? "text-destructive" : "text-muted-foreground")}>{rowText(p)}</p>
      </div>
      {analyzing ? (
        <span className="shrink-0 text-sm text-muted-foreground tabular-nums">
          {p.step_number ? `step ${p.step_number} of ${p.step_count}` : "starting"}
        </span>
      ) : (
        <span suppressHydrationWarning className="shrink-0 text-sm text-muted-foreground tabular-nums">
          {timeAgo(p.created_at)}
        </span>
      )}
      {failed ? (
        <Button variant="outline" className="min-h-11 px-4" disabled={busy} onClick={onRetry}>
          Retry
        </Button>
      ) : null}
      {!analyzing ? (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="ghost" size="icon" className="size-11" aria-label="More" />}>
            <MoreHorizontal aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-64">
            <DropdownMenuItem
              className="min-h-11 flex-col items-start gap-0.5"
              disabled={!p.removable}
              onClick={onRemove}
            >
              Remove
              {!p.removable ? <span className="text-xs text-muted-foreground">{HELD_REASON}</span> : null}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
      {analyzing ? (
        <span
          aria-hidden
          className="absolute inset-x-0 bottom-0 h-0.5 origin-left bg-primary transition-transform motion-reduce:transition-none"
          style={{ transform: `scaleX(${progress})` }}
        />
      ) : null}
    </li>
  );
}
