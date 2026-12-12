"use client";

import { Loader2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { categoryLabel } from "@/lib/creator-pricing";
import {
  rulesDraft,
  rulesError,
  toRulesBody,
  validFactor,
  type PricingRulesView,
  type RulesDraft,
} from "@/lib/pricing-rules";
import { actionErrorMessage } from "@/lib/setup";
import { INPUT, LABEL } from "./styles";

const SAVED = "Saved. The next offer run uses these rules.";

const FACTOR_INPUT = `${INPUT} w-24 tabular-nums`;

/** One multiplier: a label, then `×` and its field. */
function FactorField({
  id,
  label,
  value,
  invalid,
  describedBy,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  invalid: boolean;
  describedBy?: string;
  onChange(value: string): void;
}) {
  return (
    <div className="flex min-h-14 items-center justify-between gap-4 px-4 py-2">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <span className="inline-flex items-center gap-2 text-sm text-muted-foreground">
        ×
        <input
          id={id}
          type="text"
          inputMode="decimal"
          value={value}
          aria-invalid={invalid ? true : undefined}
          aria-describedby={describedBy}
          onChange={(e) => onChange(e.target.value)}
          className={FACTOR_INPUT}
        />
      </span>
    </div>
  );
}

/**
 * The organization's default price multipliers: one row per category with its own default,
 * the default for all other categories and the ecosystem-partner discount. A creator's own
 * rule still wins over these. Save sends them with `PUT /api/pricing-rules`.
 */
export function PricingRules({ initial }: { initial: PricingRulesView }) {
  const router = useRouter();
  const [draft, setDraft] = useState<RulesDraft>(() => rulesDraft(initial));
  const [pending, setPending] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const ids = { add: useId(), other: useId(), partner: useId(), error: useId(), row: useId() };

  const error = rulesError(draft);
  const listed = new Set(draft.rows.map((r) => r.category));
  const addable = initial.categories.filter((c) => !listed.has(c));

  function edit(change: (d: RulesDraft) => RulesDraft) {
    setDraft((d) => change(d));
    setNotice(null);
    setSaveError(null);
  }

  function setRow(category: string, value: string) {
    edit((d) => ({ ...d, rows: d.rows.map((r) => (r.category === category ? { category, value } : r)) }));
  }

  function addRow(category: string) {
    if (!category) return;
    // A new row starts where the category stands today: the "all other categories" value.
    edit((d) => {
      const rows = [...d.rows, { category, value: d.other }];
      const order = initial.categories;
      rows.sort((a, b) => order.indexOf(a.category) - order.indexOf(b.category));
      return { ...d, rows };
    });
  }

  function removeRow(category: string) {
    edit((d) => ({ ...d, rows: d.rows.filter((r) => r.category !== category) }));
  }

  async function save() {
    if (error || pending) return;
    setPending(true);
    setSaveError(null);
    try {
      const saved = await unwrap(api.PUT("/api/pricing-rules", { body: toRulesBody(draft) }));
      setDraft(rulesDraft(saved));
      setNotice(SAVED);
      router.refresh();
    } catch (err) {
      setSaveError(actionErrorMessage(err));
    } finally {
      setPending(false);
    }
  }

  const describedBy = error ? ids.error : undefined;

  return (
    <section aria-labelledby={`${ids.row}-title`} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id={`${ids.row}-title`} className="text-lg font-semibold">
          Pricing rules
        </h2>
        <p className="text-sm text-muted-foreground">
          Every creator&apos;s price is their base fee, or views × CPM, times these multipliers.
          A creator&apos;s own rule for a category wins over them.
        </p>
      </div>

      <div className="divide-y divide-border rounded-xl border border-border">
        {draft.rows.map((row) => {
          const label = categoryLabel(row.category);
          return (
            <div key={row.category} className="flex items-center">
              <div className="flex-1">
                <FactorField
                  id={`${ids.row}-${row.category}`}
                  label={label}
                  value={row.value}
                  invalid={!validFactor(row.value)}
                  describedBy={describedBy}
                  onChange={(value) => setRow(row.category, value)}
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove ${label}`}
                className="mr-2 size-11"
                onClick={() => removeRow(row.category)}
              >
                <X aria-hidden />
              </Button>
            </div>
          );
        })}
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2">
          <label htmlFor={ids.add} className={LABEL}>
            Another category
          </label>
          <select
            id={ids.add}
            value=""
            disabled={addable.length === 0}
            onChange={(e) => addRow(e.target.value)}
            className={`${INPUT} w-60`}
          >
            <option value="">Add a category</option>
            {addable.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </select>
        </div>
        <FactorField
          id={ids.other}
          label="All other categories"
          value={draft.other}
          invalid={!validFactor(draft.other)}
          describedBy={describedBy}
          onChange={(other) => edit((d) => ({ ...d, other }))}
        />
        <FactorField
          id={ids.partner}
          label="Ecosystem partner discount"
          value={draft.partner}
          invalid={!validFactor(draft.partner)}
          describedBy={describedBy}
          onChange={(partner) => edit((d) => ({ ...d, partner }))}
        />
      </div>

      {error ? (
        <p id={ids.error} className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
      {saveError ? (
        <p role="alert" className="text-sm text-destructive">
          {saveError}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      ) : null}

      <div className="flex justify-end">
        <Button className="min-h-11 gap-2 px-4" disabled={Boolean(error) || pending} onClick={() => void save()}>
          {pending ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : null}
          {pending ? "Saving…" : "Save pricing rules"}
        </Button>
      </div>
    </section>
  );
}
