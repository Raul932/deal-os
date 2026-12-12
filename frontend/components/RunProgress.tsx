"use client";

import { CircleAlert, CircleCheck, Loader2, type LucideIcon } from "lucide-react";

import { stepLabel, type RunEvent, type RunStatus } from "@/lib/sse";
import { cn } from "@/lib/utils";

const STATUS: Record<RunStatus, { word: string; icon: LucideIcon; iconClass: string }> = {
  running: { word: "Running", icon: Loader2, iconClass: "animate-spin text-muted-foreground motion-reduce:animate-none" },
  done: { word: "Done", icon: CircleCheck, iconClass: "text-severity-clean" },
  error: { word: "Failed", icon: CircleAlert, iconClass: "text-destructive" },
};

/** A pipeline run's steps in the order their events arrived (build `steps` with `upsertStep`). */
export function RunProgress({ steps }: { steps: readonly RunEvent[] }) {
  if (steps.length === 0) return null;
  return (
    <div aria-live="polite" className="rounded-xl border border-border bg-card/60 p-2">
      <ol aria-label="Run progress" className="flex flex-col">
        {steps.map((event) => {
          const { word, icon: Icon, iconClass } = STATUS[event.status];
          return (
            <li key={event.step} className="flex min-h-11 items-start gap-3 rounded-lg px-3 py-2.5">
              <Icon
                aria-hidden
                data-testid={event.status === "running" ? "step-spinner" : undefined}
                className={cn("mt-0.5 size-4 shrink-0", iconClass)}
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="text-sm font-medium">{stepLabel(event.step)}</span>
                  <span
                    className={cn(
                      "text-xs",
                      event.status === "error" ? "text-destructive" : "text-muted-foreground",
                    )}
                  >
                    {word}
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
      </ol>
    </div>
  );
}
