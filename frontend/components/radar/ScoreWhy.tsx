"use client";

import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { cn } from "cn";
import { formatPoints, formatScore, sortedParts, type ScorePart } from "@/lib/radar";

/**
 * The opportunity's score as a disclosure (#158): "Why 64%" opens the parts that add up to it,
 * most points first. It sits in the card header's wrapping row; the open list takes a full row
 * of its own under the header.
 */
export function ScoreWhy({ score, parts }: { score: number; parts: readonly ScorePart[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className="-mr-2 inline-flex min-h-11 items-center gap-1 rounded-md px-2 text-sm font-semibold tabular-nums outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {`Why ${formatScore(score)}`}
        <ChevronDown aria-hidden className={cn("size-4 transition-transform motion-reduce:transition-none", open && "rotate-180")} />
      </button>
      {open && (
        <ul
          id={id}
          aria-label="Score parts"
          className="flex basis-full flex-col gap-1 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm"
        >
          {sortedParts(parts).map((p) => (
            <li key={p.key} className="flex items-baseline justify-between gap-4">
              <span>
                {p.label}
                {p.estimated && <span className="text-muted-foreground"> (estimate)</span>}
                {p.key === "contact" && <span className="text-muted-foreground"> (at scan time)</span>}
              </span>
              <span className={cn("font-medium tabular-nums", (p.points === 0 || p.unknown) && "text-muted-foreground")}>
                {p.unknown ? "unknown" : formatPoints(p.points)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
