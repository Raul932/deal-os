import { CircleCheck, RotateCcw, TriangleAlert } from "lucide-react";
import { cn } from "cn";
import type { Totals } from "@/lib/offer-state";
import { formatEur } from "@/lib/pricing";

export interface OfferTotalsProps {
  totals: Totals;
  edited: boolean;
  onResetAll(): void;
  /** Positioning (sticky) belongs to the page layout. */
  className?: string;
}

/**
 * A tier's total against the brief's budget, recomputed on the client as edits happen. Tier 2
 * goes past the budget by design, so it shows no left or over line.
 */
export function OfferTotals({ totals, edited, onResetAll, className }: OfferTotalsProps) {
  const { tier, totalCents, includedCount, editableCount, budgetCents } = totals;
  const remainingCents = tier === 1 ? totals.remainingCents : null;
  const over = remainingCents !== null && remainingCents < 0;

  return (
    <aside
      aria-label="Offer totals"
      className={cn("flex flex-col gap-3 rounded-xl border border-border bg-card p-5", className)}
    >
      <h2 className="text-sm font-medium text-muted-foreground">{`Tier ${tier} total`}</h2>
      <div aria-live="polite" className="flex flex-col gap-1">
        <p className="text-3xl font-semibold tabular-nums">{formatEur(totalCents)}</p>
        {budgetCents !== null && (
          <p className="text-sm text-muted-foreground tabular-nums">
            {`of ${formatEur(budgetCents)} budget`}
          </p>
        )}
      </div>

      {remainingCents !== null && (
        <p
          data-state={over ? "over" : "within"}
          className={cn(
            "flex items-center gap-1.5 text-sm font-medium tabular-nums",
            over ? "text-severity-hard" : "text-severity-clean",
          )}
        >
          {over ? (
            <TriangleAlert aria-hidden className="size-4" />
          ) : (
            <CircleCheck aria-hidden className="size-4" />
          )}
          <span>
            {over
              ? `${formatEur(-remainingCents)} over budget`
              : `${formatEur(remainingCents)} left`}
          </span>
        </p>
      )}

      <p className="text-sm text-muted-foreground">{`${includedCount} of ${editableCount} included`}</p>

      {edited && (
        <div className="flex items-center justify-between gap-2 border-t border-border pt-3">
          <span className="text-sm text-muted-foreground">Edited · not saved</span>
          <button
            type="button"
            onClick={onResetAll}
            className="inline-flex min-h-11 items-center gap-1 rounded-md px-2 text-sm font-medium outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <RotateCcw aria-hidden className="size-4" />
            Reset all
          </button>
        </div>
      )}
    </aside>
  );
}
