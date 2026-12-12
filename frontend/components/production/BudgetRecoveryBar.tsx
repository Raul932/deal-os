import type { ReactNode } from "react";
import { budgetSentence, type BudgetRecovery } from "@/lib/production";

/**
 * "Budget €X → €Y covered by N approved slots (Z%)", with a bar: the backend's `budget_recovery`, as sent.
 * `children` (the publish action) ride in the same sticky card, so they stay in reach.
 */
export function BudgetRecoveryBar({ recovery, children }: { recovery: BudgetRecovery; children?: ReactNode }) {
  const barPercent = Math.min(Math.max(recovery.percent, 0), 100);
  return (
    <div className="sticky top-0 z-10 -mx-1 flex flex-col gap-3 rounded-xl border border-border bg-card/95 p-5 backdrop-blur">
      <p className="text-base font-semibold tabular-nums">{budgetSentence(recovery)}</p>
      <div
        role="progressbar"
        aria-label="Budget covered"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={barPercent}
        className="h-3 w-full overflow-hidden rounded-full bg-muted"
      >
        <div
          className="h-full rounded-full bg-severity-clean transition-[width] motion-reduce:transition-none"
          style={{ width: `${barPercent}%` }}
        />
      </div>
      {children}
    </div>
  );
}
