"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { budgetSentence, type BudgetRecovery } from "@/lib/production";
import { BudgetEditor } from "./BudgetEditor";

/**
 * "Budget €X → €Y covered by N approved slots (Z%)", with a bar: the backend's `budget_recovery`,
 * as sent. Without a budget (#116) it reads "€Y covered by N approved slots" over an empty bar,
 * with "Add budget". Given a `productionId` the budget is added or edited here.
 * `children` (the publish action) ride in the same sticky card, so they stay in reach.
 */
export function BudgetRecoveryBar({
  recovery,
  productionId,
  children,
}: {
  recovery: BudgetRecovery;
  productionId?: number;
  children?: ReactNode;
}) {
  const [editing, setEditing] = useState(false);
  const hasBudget = recovery.budget_eur != null && recovery.percent != null;
  const barPercent = hasBudget ? Math.min(Math.max(recovery.percent ?? 0, 0), 100) : 0;
  return (
    <div className="sticky top-0 z-10 -mx-1 flex flex-col gap-3 rounded-xl border border-border bg-card/95 p-5 backdrop-blur">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-base font-semibold tabular-nums">{budgetSentence(recovery)}</p>
        {productionId !== undefined && !editing ? (
          <Button variant="outline" className="min-h-11 px-4" onClick={() => setEditing(true)}>
            {hasBudget ? "Edit budget" : "Add budget"}
          </Button>
        ) : null}
      </div>
      {editing && productionId !== undefined ? (
        <BudgetEditor productionId={productionId} budget={recovery.budget_eur ?? null} onClose={() => setEditing(false)} />
      ) : null}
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
      {!hasBudget ? (
        <p className="text-sm text-muted-foreground">Add the production budget to see what share the approved slots cover.</p>
      ) : null}
      {children}
    </div>
  );
}
