"use client";

import { Check, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";

import { stepLabel, type RunEvent } from "@/lib/sse";
import { cn } from "@/lib/utils";

/** Milliseconds as "3.1 s"; under a tenth of a second (a cached step) as "< 0.1 s", not "0.0 s". */
export function formatDuration(ms: number): string {
  if (ms < 100) return "< 0.1 s";
  return `${(ms / 1000).toFixed(1)} s`;
}

export interface RunProgressProps {
  /** In the order their events arrived (build them with `upsertStep`). */
  steps: readonly RunEvent[];
  /**
   * Every step of the run, in pipeline order. Each one shows from the start, waiting until its
   * first event; steps outside the list show after it, in arrival order.
   */
  order?: readonly string[];
  /** How long each finished step took, in ms, keyed by step. Wins over the time measured here. */
  durations?: Readonly<Record<string, number>>;
  /** Off: only the words ("Running", "Done"), for a run resumed after a reload. */
  timed?: boolean;
  /** Names a step; defaults to the Deal Room's plain step names. */
  label?: (step: string) => string;
}

type Status = "waiting" | "running" | "done" | "failed";
type Times = Readonly<Record<string, { start?: number; end?: number }>>;

/** When each step was first seen running, and when it was first seen done. */
function recordTimes(times: Times, steps: readonly RunEvent[], now: number): Times {
  let next: Record<string, { start?: number; end?: number }> | null = null;
  for (const { step, status } of steps) {
    const seen = times[step] ?? {};
    if (status === "running" && seen.start === undefined) {
      next ??= { ...times };
      next[step] = { start: now };
    } else if (status === "done" && seen.start !== undefined && seen.end === undefined) {
      next ??= { ...times };
      next[step] = { ...seen, end: now };
    }
  }
  return next ?? times;
}

function rowsOf(steps: readonly RunEvent[], order: readonly string[] | undefined) {
  if (!order) return steps.map((event) => ({ step: event.step, event }));
  const byStep = new Map(steps.map((event) => [event.step, event]));
  const known = new Set(order);
  return [
    ...order.map((step) => ({ step, event: byStep.get(step) })),
    ...steps.filter((event) => !known.has(event.step)).map((event) => ({ step: event.step, event })),
  ];
}

/** A pipeline run as v0's step list: a progress bar, then each step with its state and time. */
export function RunProgress({ steps, order, durations, timed = true, label = stepLabel }: RunProgressProps) {
  const [times, setTimes] = useState<Times>({});
  const [now, setNow] = useState(0);
  const anyRunning = timed && steps.some((event) => event.status === "running");

  // Record start and end times when a step's state changes, during render (React's "adjust state
  // when a prop changes" pattern). Keyed by the states, not the array, which callers may rebuild.
  const key = steps.map((event) => `${event.step}:${event.status}`).join("|");
  const [seenKey, setSeenKey] = useState("");
  if (timed && key !== seenKey) {
    setSeenKey(key);
    // No steps: a new run starts, so the last run's times go.
    setTimes((current) => (steps.length === 0 ? {} : recordTimes(current, steps, performance.now())));
  }

  useEffect(() => {
    if (!anyRunning) return;
    const tick = setInterval(() => setNow(performance.now()), 100);
    return () => clearInterval(tick);
  }, [anyRunning]);

  const rows = rowsOf(steps, order);
  if (rows.length === 0) return null;
  const done = rows.filter((row) => row.event?.status === "done").length;
  const progress = done / rows.length;

  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <div
        className="h-1 overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-label="Run progress"
        aria-valuenow={Math.round(progress * 100)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className="h-full rounded-full bg-primary transition-all duration-500"
          style={{ width: `${progress * 100}%` }}
        />
      </div>
      <ol aria-label="Run progress" className="flex flex-col gap-1.5">
        {rows.map(({ step, event }, i) => {
          const status: Status = !event ? "waiting" : event.status === "error" ? "failed" : event.status;
          const seen = times[step];
          let text: string;
          if (status === "waiting") text = "Waiting";
          else if (status === "failed") text = "Failed";
          else if (status === "running") {
            const ms = seen?.start === undefined ? 0 : Math.max(0, now - seen.start);
            text = timed ? `Running · ${(ms / 1000).toFixed(1)} s` : "Running";
          } else {
            const measured =
              seen?.start !== undefined && seen.end !== undefined ? seen.end - seen.start : undefined;
            const ms = durations?.[step] ?? (timed ? measured : undefined);
            text = ms === undefined ? "Done" : `Done · ${formatDuration(ms)}`;
          }
          return (
            <li
              key={step}
              className={cn(
                "relative flex items-start gap-3 overflow-hidden rounded-lg px-3 py-2 transition-colors",
                status === "running" && "bg-primary/8 ring-1 ring-primary/25",
                status === "failed" && "bg-block/10 ring-1 ring-block/30",
              )}
            >
              {status === "running" && (
                <span className="scan-bar pointer-events-none absolute inset-0 animate-scan" aria-hidden />
              )}
              <span
                className={cn(
                  "relative mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full text-[10px]",
                  status === "done" && "bg-clean/15 text-clean",
                  status === "running" && "bg-primary/20 text-primary",
                  status === "waiting" && "bg-muted text-muted-foreground",
                  status === "failed" && "bg-block/20 text-block",
                )}
              >
                {status === "done" && <Check className="size-3" aria-hidden />}
                {status === "running" && (
                  <Loader2
                    className="size-3 animate-spin motion-reduce:animate-none"
                    aria-hidden
                    data-testid="step-spinner"
                  />
                )}
                {status === "failed" && <X className="size-3" aria-hidden />}
                {status === "waiting" && <span className="num">{i + 1}</span>}
              </span>
              <div className="relative flex min-w-0 flex-1 flex-col">
                <div className="flex items-center justify-between gap-3">
                  <span className={cn("text-sm", status === "waiting" ? "text-muted-foreground" : "text-foreground")}>
                    {label(step)}
                  </span>
                  <span
                    className={cn(
                      "num shrink-0 text-xs",
                      status === "done" && "text-clean",
                      status === "running" && "text-primary",
                      status === "waiting" && "text-muted-foreground/60",
                      status === "failed" && "text-block",
                    )}
                  >
                    {text}
                  </span>
                </div>
                {event?.detail ? (
                  <span
                    className={cn(
                      "text-xs leading-relaxed break-words",
                      status === "failed" ? "text-block" : "text-muted-foreground",
                    )}
                  >
                    {event.detail}
                  </span>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
