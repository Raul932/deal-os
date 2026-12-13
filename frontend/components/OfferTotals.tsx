import { CircleCheck, Loader2, RotateCcw, Save, Target, TriangleAlert, Undo2 } from "lucide-react";
import { cn } from "cn";
import { budgetShare } from "@/lib/deals";
import { servingLine, type FunnelStage } from "@/lib/funnel";
import type { Totals } from "@/lib/offer-state";
import { formatEur } from "@/lib/pricing";
import { ReachFigures } from "./offer/ReachFigures";

export interface OfferTotalsProps {
  totals: Totals;
  /** Blocked and excluded creators, never in the total. */
  blockedCount: number;
  /** Creators that differ from the last save. */
  unsaved: number;
  saving: boolean;
  saveError: string | null;
  /** The screen differs from the run's offer: "Back to the run's offer" is offered. */
  differsFromRun: boolean;
  onSave(): void;
  onDiscard(): void;
  onClearEdits(): void;
  /** A Won deal (#131): no Save and no "Back to the run's offer"; unsaved edits can only be discarded. */
  locked?: boolean;
  /**
   * How many included lines serve the brief's stage (#131, `servingCount`): "1 of 3 lines serve
   * awareness". Null or left out when the brief has no stage: no line.
   */
  funnel?: { serving: number; lines: number; stage: FunnelStage } | null;
  /** Positioning (sticky) belongs to the page layout. */
  className?: string;
}

/**
 * A tier's total against the brief's budget, recomputed on the client as edits happen, and the
 * save bar. Tier 2 goes past the budget by design, so it shows no meter and no left or over line.
 */
export function OfferTotals({
  totals,
  blockedCount,
  unsaved,
  saving,
  saveError,
  differsFromRun,
  onSave,
  onDiscard,
  onClearEdits,
  locked = false,
  funnel = null,
  className,
}: OfferTotalsProps) {
  const { tier, totalCents, includedCount, editableCount, budgetCents } = totals;
  const remainingCents = tier === 1 ? totals.remainingCents : null;
  const over = remainingCents !== null && remainingCents < 0;
  const share = tier === 1 ? budgetShare(totalCents, budgetCents) : null;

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

      {share !== null && budgetCents !== null && (
        <div
          role="meter"
          aria-label="Share of the budget"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
          data-state={over ? "over" : "within"}
          className="h-2 w-full overflow-hidden rounded-full bg-muted"
        >
          <div
            className={cn("h-full rounded-full transition-[width] motion-reduce:transition-none", over ? "bg-severity-hard" : "bg-primary")}
            style={{ width: `${share * 100}%` }}
          />
        </div>
      )}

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

      <p className="text-sm text-muted-foreground">
        {`${includedCount} of ${editableCount} in the offer`}
        {blockedCount > 0 ? ` · ${blockedCount} blocked` : ""}
      </p>

      <ReachFigures projectedViews={totals.projectedViews} cpmCents={totals.cpmCents} />

      {funnel && (
        <p className="flex items-center gap-1.5 text-sm text-muted-foreground tabular-nums">
          <Target aria-hidden className="size-4" />
          {servingLine(funnel, funnel.stage)}
        </p>
      )}

      <div className="flex flex-col gap-3 border-t border-border pt-3">
        {unsaved === 0 ? (
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <CircleCheck aria-hidden className="size-4" />
            All changes saved
          </p>
        ) : (
          <>
            <p className="text-sm font-medium">
              {unsaved === 1 ? "1 unsaved change" : `${unsaved} unsaved changes`}
            </p>
            <div className="flex items-center gap-2">
              {!locked && (
                <button
                  type="button"
                  onClick={onSave}
                  disabled={saving}
                  className="inline-flex min-h-11 flex-1 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground outline-none transition-colors hover:bg-primary/90 focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60"
                >
                  {saving ? (
                    <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
                  ) : (
                    <Save aria-hidden className="size-4" />
                  )}
                  {saving ? "Saving" : "Save"}
                </button>
              )}
              <button
                type="button"
                onClick={onDiscard}
                disabled={saving}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-border px-3 text-sm font-medium outline-none transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60"
              >
                <Undo2 aria-hidden className="size-4" />
                Discard
              </button>
            </div>
          </>
        )}
        {saveError ? (
          <p role="alert" className="flex items-start gap-1.5 text-sm text-severity-hard">
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
            {saveError}
          </p>
        ) : null}
        {differsFromRun && !locked && (
          <button
            type="button"
            onClick={onClearEdits}
            disabled={saving}
            className="inline-flex min-h-11 w-fit items-center gap-1.5 rounded-md px-1 text-sm font-medium text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60"
          >
            <RotateCcw aria-hidden className="size-4" />
            {"Back to the run's offer"}
          </button>
        )}
      </div>
    </aside>
  );
}
