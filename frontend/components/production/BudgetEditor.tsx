"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent, type KeyboardEvent } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Button } from "@/components/ui/button";
import { updateProduction } from "@/lib/production-update";
import { actionErrorMessage } from "@/lib/setup";

/** The typed budget in euros, or why it is not one. Spaces, commas and "€" are ignored. */
export function parseBudget(text: string): { ok: true; value: number } | { ok: false; error: string } {
  const cleaned = text.replace(/[\s,€]/g, "");
  const value = Number(cleaned);
  if (cleaned === "" || !Number.isFinite(value) || value <= 0) {
    return { ok: false, error: "Enter a budget above €0" };
  }
  return { ok: true, value };
}

/**
 * The production budget, typed in euros (#116). Enter or Save sends it; "Remove budget" clears
 * it. The page is read again after each change, so the bar shows the backend's percent.
 */
export function BudgetEditor({
  productionId,
  budget,
  onClose,
}: {
  productionId: number;
  budget: number | null;
  onClose: () => void;
}) {
  const router = useRouter();
  const [text, setText] = useState(budget == null ? "" : String(budget));
  const [saving, setSaving] = useState(false);
  const [refreshing, startRefresh] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const busy = saving || refreshing;

  async function send(value: number | null) {
    if (saving) return;
    setSaving(true);
    setError(null);
    try {
      await updateProduction(productionId, { budget_eur: value });
      startRefresh(() => router.refresh());
      onClose();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const parsed = parseBudget(text);
    if (!parsed.ok) setError(parsed.error);
    else void send(parsed.value);
  }

  function onKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape" && !saving) onClose();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm font-medium">
          Production budget (€)
          <input
            autoFocus
            inputMode="decimal"
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onKey}
            placeholder="250000"
            aria-invalid={error ? true : undefined}
            className="h-11 w-40 rounded-lg border border-input bg-transparent px-3 text-sm tabular-nums outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
          />
        </label>
        <Button type="submit" className="min-h-11 px-4" disabled={busy}>
          Save
        </Button>
        <Button type="button" variant="ghost" className="min-h-11 px-4" disabled={busy} onClick={onClose}>
          Cancel
        </Button>
        {budget != null ? (
          <Button type="button" variant="ghost" className="min-h-11 px-4" disabled={busy} onClick={() => void send(null)}>
            Remove budget
          </Button>
        ) : null}
      </div>
      {error ? <ErrorNote message={error} /> : null}
    </form>
  );
}
