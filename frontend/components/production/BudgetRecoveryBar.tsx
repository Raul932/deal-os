import { budgetFigures, budgetSentence } from "@/lib/production";

/**
 * "Budget €X → €Y covered by N approved slots (Z%)", with a bar. The caller passes the values
 * of the slots that count (`isCovered`), so Phase 3 can pass its edited slot list.
 */
export function BudgetRecoveryBar({
  budgetEur,
  coveredValuesEur,
}: {
  budgetEur: number;
  coveredValuesEur: readonly number[];
}) {
  const figures = budgetFigures(budgetEur, coveredValuesEur);
  return (
    <div className="sticky top-0 z-10 -mx-1 flex flex-col gap-3 rounded-xl border border-border bg-card/95 p-5 backdrop-blur">
      <p className="text-base font-semibold tabular-nums">{budgetSentence(figures)}</p>
      <div
        role="progressbar"
        aria-label="Budget covered"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={figures.barPercent}
        className="h-3 w-full overflow-hidden rounded-full bg-muted"
      >
        <div
          className="h-full rounded-full bg-severity-clean transition-[width] motion-reduce:transition-none"
          style={{ width: `${figures.barPercent}%` }}
        />
      </div>
    </div>
  );
}
