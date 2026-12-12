"use client";

import { Circle, CircleAlert, CircleCheck, Loader2, type LucideIcon } from "lucide-react";

import { stepLabel, type RunEvent, type RunStatus } from "@/lib/sse";
import { cn } from "@/lib/utils";

const STATUS: Record<RunStatus, { word: string; icon: LucideIcon; iconClass: string }> = {
  running: { word: "Running", icon: Loader2, iconClass: "animate-spin text-muted-foreground motion-reduce:animate-none" },
  done: { word: "Done", icon: CircleCheck, iconClass: "text-severity-clean" },
  error: { word: "Failed", icon: CircleAlert, iconClass: "text-destructive" },
};

/** Milliseconds as "3.1 s"; under a tenth of a second (a cached step) as "< 0.1 s", not "0.0 s". */
export function formatDuration(ms: number): string {
  if (ms < 100) return "< 0.1 s";
  return `${(ms / 1000).toFixed(1)} s`;
}

export interface RunProgressProps {
  /** In the order their events arrived (build them with `upsertStep`). */
  steps: readonly RunEvent[];
  /** How long each finished step took, in ms, keyed by step. */
  durations?: Readonly<Record<string, number>>;
  /** Steps not started yet, shown greyed after the others. */
  waiting?: readonly string[];
  /** Names a step; defaults to the Deal Room's plain step names. */
  label?: (step: string) => string;
}

/** A pipeline run as a vertical timeline: each step's plain name, its detail and, once done, its time. */
export function RunProgress({ steps, durations, waiting = [], label = stepLabel }: RunProgressProps) {
  if (steps.length === 0 && waiting.length === 0) return null;
  return (
    <div aria-live="polite" className="rounded-xl border border-border bg-card/60 px-4 py-3">
      <ol aria-label="Run progress" className="flex flex-col">
        {steps.map((event, i) => {
          const { word, icon: Icon, iconClass } = STATUS[event.status];
          const duration = event.status === "done" ? durations?.[event.step] : undefined;
          const last = i === steps.length - 1 && waiting.length === 0;
          return (
            <li key={event.step} className="relative flex gap-3 pb-3 last:pb-0">
              {/* The rail between this step's dot and the next one's. */}
              {!last && <span aria-hidden className="absolute top-6 bottom-0 left-2 w-px -translate-x-1/2 bg-border" />}
              <Icon
                aria-hidden
                data-testid={event.status === "running" ? "step-spinner" : undefined}
                className={cn("relative mt-0.5 size-4 shrink-0 bg-card", iconClass)}
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="text-sm font-medium">{label(event.step)}</span>
                  <span
                    className={cn(
                      "shrink-0 text-xs tabular-nums",
                      event.status === "error" ? "text-destructive" : "text-muted-foreground",
                    )}
                  >
                    {duration === undefined ? word : `${word} · ${formatDuration(duration)}`}
                  </span>
                </div>
                {event.detail ? (
                  <p
                    className={cn(
                      "mt-0.5 text-sm break-words",
                      event.status === "error" ? "text-destructive" : "text-muted-foreground",
                    )}
                  >
                    {event.detail}
                  </p>
                ) : null}
              </div>
            </li>
          );
        })}
        {waiting.map((step) => (
          <li key={step} className="flex min-h-11 items-start gap-3 rounded-lg px-3 py-2.5 text-muted-foreground/70">
            <Circle aria-hidden className="mt-0.5 size-4 shrink-0" />
            <div className="flex min-w-0 flex-1 items-baseline justify-between gap-3">
              <span className="text-sm">{label(step)}</span>
              <span className="text-xs">Waiting</span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
