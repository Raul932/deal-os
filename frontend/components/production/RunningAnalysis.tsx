"use client";

import { Loader2, TriangleAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import type { ProductionAnalysis } from "@/lib/production";
import { useProductionRuns } from "@/lib/production-runs";
import { analyzeProduction, type ProductionRun } from "@/lib/production-update";
import { stepText } from "@/lib/script-runs";
import { POLL_INTERVAL_MS } from "@/lib/use-creator-polling";

type Production = ProductionAnalysis["production"];

/**
 * The production's run, kept fresh: while it analyzes, `GET /api/productions/{id}` every 2 s
 * (skipped while the tab is hidden). When it stops analyzing the page is re-read, so the server
 * renders the results, and the console's run tracker is told. `start()` runs it again.
 */
export function useProductionRun(productionId: number, initial: ProductionRun) {
  const router = useRouter();
  const runs = useProductionRuns();
  const [run, setRun] = useState(initial);
  const [seen, setSeen] = useState(initial);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef({ router, refreshRuns: runs.refresh });
  useEffect(() => {
    latest.current = { router, refreshRuns: runs.refresh };
  });

  // A server re-render brings a newer run: take it.
  if (initial !== seen) {
    setSeen(initial);
    setRun(initial);
  }

  const analyzing = run.status === "analyzing";
  useEffect(() => {
    if (!analyzing) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      if (document.visibilityState !== "hidden") {
        try {
          const fresh = await unwrap(
            api.GET("/api/productions/{production_id}", { params: { path: { production_id: productionId } } }),
          );
          if (stopped) return;
          setRun(fresh.production.run);
          if (fresh.production.run.status !== "analyzing") {
            latest.current.router.refresh();
            void latest.current.refreshRuns();
            return;
          }
        } catch {
          if (stopped) return;
          // Keep the last state: the next poll tries again.
        }
      }
      timer = setTimeout(() => void poll(), POLL_INTERVAL_MS);
    }
    timer = setTimeout(() => void poll(), POLL_INTERVAL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [analyzing, productionId]);

  async function start() {
    if (starting) return;
    setStarting(true);
    setError(null);
    try {
      setRun(await analyzeProduction(productionId));
      void runs.refresh();
      // The page re-renders with the run going, so its controls lock until it is done.
      router.refresh();
    } catch (err) {
      setError(briefErrorMessage(err));
    } finally {
      setStarting(false);
    }
  }

  return { run, start, starting, error };
}

/**
 * The results page while the first analysis runs, or after it failed with nothing saved: the
 * eight steps as the server saved them. It turns into the results on its own when the run is done.
 */
export function RunningAnalysis({ production }: { production: Production }) {
  const { run, start, starting, error } = useProductionRun(production.id, production.run);
  const started = new Set(run.events.map((e) => e.step));
  const waiting = run.step_names.filter((step) => !started.has(step));
  const failed = run.status === "failed";
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <header>
        <h2 className="text-xl font-semibold tracking-tight">{production.title}</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {failed
            ? "The analysis stopped before any slot was saved."
            : "Analyzing. You can leave this page: the results open here when it is done."}
        </p>
      </header>
      <RunProgress steps={run.events} waiting={waiting} label={stepText} />
      {failed ? (
        <div className="flex flex-col items-start gap-3">
          {run.error && !run.events.some((e) => e.status === "error") ? <ErrorNote message={run.error} /> : null}
          <Button className="min-h-11 px-4" disabled={starting} onClick={() => void start()}>
            Run again
          </Button>
        </div>
      ) : null}
      {error ? <ErrorNote message={error} /> : null}
    </div>
  );
}

/**
 * Above the results: "Updating prices and sponsors…" while the analysis re-runs (after a type or
 * cast change), the warning of a run that saved but did not check every scene, or why the last
 * run failed. Both of the last two offer "Run again". Nothing when the run is ready and clean.
 */
export function RunStatusLine({ productionId, run: initial }: { productionId: number; run: ProductionRun }) {
  const { run, start, starting, error } = useProductionRun(productionId, initial);
  if (run.status === "analyzing") {
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
        Updating prices and sponsors…
      </p>
    );
  }
  if (!run.error) return error ? <ErrorNote message={error} /> : null;
  const failed = run.status === "failed";
  return (
    <div className="flex flex-col gap-2">
      <div
        role={failed ? "alert" : "status"}
        className={
          failed
            ? "flex flex-wrap items-center gap-3 rounded-lg bg-destructive/10 px-3 py-2.5 text-sm text-destructive"
            : "flex flex-wrap items-center gap-3 rounded-lg bg-muted px-3 py-2.5 text-sm"
        }
      >
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
        <span className="min-w-0 flex-1">{failed ? `The last analysis failed: ${run.error}` : run.error}</span>
        <Button variant="outline" className="min-h-11 px-4" disabled={starting} onClick={() => void start()}>
          Run again
        </Button>
      </div>
      {error ? <ErrorNote message={error} /> : null}
    </div>
  );
}
