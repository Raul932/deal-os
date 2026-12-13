"use client";

import { formatBuilt } from "@/lib/deals";
import type { Offer } from "@/lib/offer-state";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";

const DOT: Record<Offer["events"][number]["kind"], string> = {
  built: "bg-primary",
  edited: "bg-muted-foreground",
  status: "bg-severity-clean",
  archived: "bg-severity-soft",
  restored: "bg-severity-soft",
  terms: "bg-muted-foreground",
  client: "bg-primary",
};

/** The deal's activity, newest first: the build, each save, each term and status change, the client's answer. */
export function DealActivity({ events }: { events: Offer["events"] }) {
  const now = useNow();
  const newestFirst = [...events].reverse();
  return (
    <section aria-labelledby="activity-heading" className="rounded-xl border border-border bg-card p-5">
      <h2 id="activity-heading" className="text-sm font-medium text-muted-foreground">
        Activity
      </h2>
      {newestFirst.length === 0 ? (
        <p className="mt-3 text-sm text-muted-foreground">Nothing yet.</p>
      ) : (
        <ol className="mt-3 flex flex-col gap-3">
          {newestFirst.map((event, i) => (
            <li key={`${event.at}-${i}`} className="flex gap-3 text-sm">
              <span aria-hidden className={cn("mt-1.5 size-2 shrink-0 rounded-full", DOT[event.kind])} />
              <div className="min-w-0">
                <p className="break-words">{event.detail}</p>
                <time dateTime={event.at} className="text-xs text-muted-foreground">
                  {now ? formatBuilt(event.at, now) : null}
                </time>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
