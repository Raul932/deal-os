"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import {
  categoryLabel,
  changeCount,
  draftError,
  draftFromCreator,
  ruleKind,
  toPreviewBody,
  toUpdateBody,
  type CreatorPricing,
  type PricingDraft,
  type Rule,
  type RuleKind,
} from "@/lib/creator-pricing";
import type { CreatorSummary } from "@/lib/creators";
import { formatEur, toCents } from "@/lib/pricing";
import { actionErrorMessage } from "@/lib/setup";
import { cn } from "@/lib/utils";

/** The wait after the last keystroke before the prices are asked for again. */
export const PREVIEW_DELAY_MS = 200;

const SAVED = "Saved. The next offer run uses these rules.";

const FIELD =
  "h-11 rounded-lg border border-border bg-card px-3 text-sm tabular-nums placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none aria-invalid:border-destructive";

const KINDS: { kind: RuleKind; label: string }[] = [
  { kind: "default", label: "Default" },
  { kind: "own", label: "Own" },
  { kind: "never", label: "Never" },
];

function money(eur: number | null | undefined): string {
  return eur == null ? "—" : formatEur(toCents(eur));
}

/**
 * A creator's pricing rules: a fixed base fee or views × CPM, and per category the
 * organization's default, the creator's own multiplier or never. Every price shown comes
 * from the backend's preview of the unsaved rules; Save sends them with `PATCH`.
 */
export function CreatorPricingEditor({
  creator,
  initial,
  onSaved,
}: {
  creator: CreatorSummary;
  initial: CreatorPricing;
  onSaved?(creator: CreatorSummary): void;
}) {
  const router = useRouter();
  const [saved, setSaved] = useState<PricingDraft>(() => draftFromCreator(creator));
  const [draft, setDraft] = useState<PricingDraft>(() => draftFromCreator(creator));
  const [view, setView] = useState<CreatorPricing>(initial);
  const [baseRows, setBaseRows] = useState<string[]>(() => initial.listed.map((r) => r.category));
  const [pending, setPending] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const propsKey = JSON.stringify([draftFromCreator(creator), initial]);
  const [syncedKey, setSyncedKey] = useState(propsKey);
  const ids = { fee: useId(), cpm: useId(), add: useId(), error: useId() };

  const categories = initial.categories;
  const rows = useMemo(() => {
    const shown = new Set([...baseRows, ...Object.keys(draft.rules), ...draft.extra]);
    return categories.filter((c) => shown.has(c));
  }, [categories, baseRows, draft.rules, draft.extra]);

  // A stored rule for a category that is no longer listed: shown so it can be removed.
  const unknownRows = useMemo(
    () => Object.keys(draft.rules).filter((c) => !categories.includes(c)),
    [categories, draft.rules],
  );

  const error = draftError(draft);
  const changes = changeCount(saved, draft);

  // New props after router.refresh() (an edit made elsewhere): rebuild from them, unless
  // there are unsaved changes or a save in flight, which must not be overwritten.
  if (propsKey !== syncedKey) {
    setSyncedKey(propsKey);
    if (changes === 0 && !pending) {
      const fresh = draftFromCreator(creator);
      setSaved(fresh);
      setDraft({ ...fresh, extra: draft.extra });
      setView(initial);
    }
  }

  // The preview: the latest draft only, 200 ms after it stops changing.
  const seq = useRef(0);
  const previewAbort = useRef<AbortController | null>(null);
  const saveAbort = useRef<AbortController | null>(null);
  const draftRef = useRef(draft);
  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);
  const previewRules = useMemo(
    () => Object.fromEntries(Object.entries(draft.rules).filter(([c]) => categories.includes(c))),
    [draft.rules, categories],
  );
  const lastAsked = useRef(
    JSON.stringify(
      toPreviewBody({
        ...draft,
        rules: Object.fromEntries(Object.entries(draft.rules).filter(([c]) => categories.includes(c))),
        extra: rows,
      }),
    ),
  );

  // Leaving the page (or hiding it in Activity) stops both requests and drops transient state.
  useEffect(
    () => () => {
      seq.current += 1;
      previewAbort.current?.abort();
      previewAbort.current = null;
      saveAbort.current?.abort();
      saveAbort.current = null;
      lastAsked.current = "";
      setPending(false);
      setNotice(null);
      setSaveError(null);
      setPreviewError(null);
    },
    [],
  );

  useEffect(() => {
    if (error) {
      // An answer still on its way is for an older draft: drop it, and ask again once valid.
      seq.current += 1;
      previewAbort.current?.abort();
      previewAbort.current = null;
      lastAsked.current = "";
      return;
    }
    const body = toPreviewBody({ ...draft, rules: previewRules, extra: rows });
    const key = JSON.stringify(body);
    if (key === lastAsked.current) return;
    const timer = setTimeout(() => {
      lastAsked.current = key;
      previewAbort.current?.abort();
      const controller = new AbortController();
      previewAbort.current = controller;
      const mine = ++seq.current;
      unwrap(
        api.POST("/api/creators/{creator_id}/pricing/preview", {
          params: { path: { creator_id: creator.id } },
          body,
          signal: controller.signal,
        }),
      ).then(
        (answer) => {
          if (mine !== seq.current) return;
          setView(answer);
          setPreviewError(null);
        },
        (err: unknown) => {
          if (mine !== seq.current) return;
          setPreviewError(actionErrorMessage(err));
        },
      );
    }, PREVIEW_DELAY_MS);
    return () => clearTimeout(timer);
  }, [draft, previewRules, rows, error, creator.id]);

  function edit(change: (d: PricingDraft) => PricingDraft) {
    setDraft((d) => change(d));
    setNotice(null);
    setSaveError(null);
  }

  function setRule(category: string, kind: RuleKind, defaultFactor: number) {
    edit((d) => {
      const rules = { ...d.rules };
      if (kind === "default") delete rules[category];
      else if (kind === "never") rules[category] = { kind: "never" };
      else if (d.rules[category]?.kind !== "own") {
        rules[category] = { kind: "own", own: String(defaultFactor) };
      }
      return { ...d, rules };
    });
  }

  function setOwn(category: string, own: string) {
    edit((d) => ({ ...d, rules: { ...d.rules, [category]: { kind: "own", own } } }));
  }

  function discard() {
    setDraft(saved);
    setSaveError(null);
  }

  async function save() {
    if (error || pending) return;
    setPending(true);
    setSaveError(null);
    const sent = draft;
    const controller = new AbortController();
    saveAbort.current = controller;
    try {
      const updated = await unwrap(
        api.PATCH("/api/creators/{creator_id}", {
          params: { path: { creator_id: creator.id } },
          body: toUpdateBody(sent),
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      const next = draftFromCreator(updated);
      setBaseRows(rows);
      setSaved(next);
      // Edits made while the save was in flight stay: they now count against the saved rules.
      const untouched = changeCount(sent, draftRef.current) === 0;
      if (untouched) setDraft({ ...next, extra: draftRef.current.extra });
      setNotice(untouched ? SAVED : null);
      onSaved?.(updated);
      router.refresh();
    } catch (err) {
      if (controller.signal.aborted) return;
      setSaveError(actionErrorMessage(err));
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }

  const listed = new Map(view.listed.map((r) => [r.category, r]));
  const addable = categories.filter((c) => !rows.includes(c));
  const premium = draft.mode === "premium";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-4">
        <div className="flex flex-col gap-2">
          <span id={`${ids.fee}-mode`} className="text-sm font-medium">
            Price starts from
          </span>
          <div role="group" aria-labelledby={`${ids.fee}-mode`} className="flex rounded-lg border border-border bg-card p-1">
            {(
              [
                ["premium", "Fixed base fee"],
                ["cpm", "Views × CPM"],
              ] as const
            ).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                aria-pressed={draft.mode === mode}
                onClick={() => edit((d) => ({ ...d, mode }))}
                className={cn(
                  "min-h-11 rounded-md px-4 text-sm font-medium",
                  draft.mode === mode ? "bg-primary text-primary-foreground" : "text-muted-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {premium ? (
          <div className="flex flex-col gap-2">
            <label htmlFor={ids.fee} className="text-sm font-medium">
              Base fee (€)
            </label>
            <input
              id={ids.fee}
              type="text"
              inputMode="decimal"
              value={draft.fee}
              aria-invalid={error && draft.mode === "premium" ? true : undefined}
              aria-describedby={error ? ids.error : undefined}
              onChange={(e) => edit((d) => ({ ...d, fee: e.target.value }))}
              className={cn(FIELD, "w-40")}
            />
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <label htmlFor={ids.cpm} className="text-sm font-medium">
              CPM (€)
            </label>
            <input
              id={ids.cpm}
              type="text"
              inputMode="decimal"
              value={draft.cpm}
              placeholder={view.tier_cpm_eur == null ? "Tier's CPM" : `${view.tier_cpm_eur} (tier)`}
              aria-describedby={error ? ids.error : undefined}
              onChange={(e) => edit((d) => ({ ...d, cpm: e.target.value }))}
              className={cn(FIELD, "w-40")}
            />
          </div>
        )}

        <p className="ml-auto flex min-h-11 flex-col items-end justify-center">
          <span className="text-sm text-muted-foreground">{premium ? "Base fee" : "Base price"}</span>
          <span className="text-xl font-semibold tabular-nums">
            {error ? "—" : view.base_eur == null ? "No views yet" : money(view.base_eur)}
          </span>
        </p>
      </div>

      {view.base_eur == null && !premium && (
        <p className="text-sm text-muted-foreground">
          Prices show once the creator&apos;s views are indexed, or with a fixed base fee.
        </p>
      )}

      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            <th scope="col" className="py-2 font-medium">
              Category
            </th>
            <th scope="col" className="py-2 font-medium">
              Rule
            </th>
            <th scope="col" className="py-2 font-medium">
              Multiplier
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              {creator.name}&apos;s price
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((category) => {
            const label = categoryLabel(category);
            const row = listed.get(category);
            const defaultFactor = row?.default_factor ?? view.other_factor;
            const rule: Rule | undefined = draft.rules[category];
            const kind = ruleKind(rule);
            return (
              <tr key={category}>
                <th scope="row" className="py-2 pr-4 text-left font-medium">
                  {label}
                </th>
                <td className="py-2 pr-4">
                  <div role="group" aria-label={`Rule for ${label}`} className="flex gap-1">
                    {KINDS.map((k) => (
                      <button
                        key={k.kind}
                        type="button"
                        aria-pressed={kind === k.kind}
                        onClick={() => setRule(category, k.kind, defaultFactor)}
                        className={cn(
                          "min-h-11 rounded-md border px-3 text-sm",
                          kind === k.kind
                            ? "border-primary bg-primary text-primary-foreground"
                            : "border-border bg-card text-muted-foreground",
                        )}
                      >
                        {k.label}
                      </button>
                    ))}
                  </div>
                </td>
                <td className="py-2 pr-4 tabular-nums">
                  {rule?.kind === "own" ? (
                    <span className="inline-flex items-center gap-1">
                      ×
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`Own multiplier for ${label}`}
                        aria-describedby={error ? ids.error : undefined}
                        value={rule.own}
                        onChange={(e) => setOwn(category, e.target.value)}
                        className={cn(FIELD, "w-20")}
                      />
                    </span>
                  ) : rule?.kind === "never" ? (
                    <span className="text-muted-foreground">No ads</span>
                  ) : (
                    <span>× {defaultFactor}</span>
                  )}
                </td>
                <td className="py-2 text-right tabular-nums">
                  {kind === "never" ? (
                    <span className="text-severity-hard">Left out of offers</span>
                  ) : (
                    money(error ? null : row?.price_eur)
                  )}
                </td>
              </tr>
            );
          })}
          {unknownRows.map((category) => {
            const label = categoryLabel(category);
            const rule = draft.rules[category];
            return (
              <tr key={category}>
                <th scope="row" className="py-2 pr-4 text-left font-medium">
                  {label}
                  <span className="block text-xs font-normal text-muted-foreground">Unknown category</span>
                </th>
                <td className="py-2 pr-4">
                  <button
                    type="button"
                    aria-label={`Remove rule for ${label}`}
                    onClick={() => setRule(category, "default", 1)}
                    className="min-h-11 rounded-md border border-border bg-card px-3 text-sm text-muted-foreground"
                  >
                    Remove
                  </button>
                </td>
                <td className="py-2 pr-4 tabular-nums">
                  {rule?.kind === "own" ? `× ${rule.own}` : "No ads"}
                </td>
                <td className="py-2 text-right tabular-nums">—</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor={ids.add} className="text-sm font-medium">
          Another category
        </label>
        <select
          id={ids.add}
          value=""
          disabled={addable.length === 0}
          onChange={(e) => {
            const category = e.target.value;
            if (category) edit((d) => ({ ...d, extra: [...d.extra, category] }));
          }}
          className={cn(FIELD, "w-60")}
        >
          <option value="">Add a category</option>
          {addable.map((c) => (
            <option key={c} value={c}>
              {categoryLabel(c)}
            </option>
          ))}
        </select>
        <span className="text-sm text-muted-foreground">
          All other categories × {view.other_factor}. Ecosystem partners × {view.partner_factor}.
        </span>
      </div>

      {error && (
        <p id={ids.error} className="text-sm text-severity-hard">
          {error}
        </p>
      )}
      {previewError && !error && (
        <p className="text-sm text-severity-hard">Prices could not be updated: {previewError}</p>
      )}
      {saveError && (
        <p role="alert" className="text-sm text-severity-hard">
          {saveError}
        </p>
      )}
      {notice && changes === 0 && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}

      {changes > 0 && (
        <div className="flex flex-wrap items-center justify-end gap-3 rounded-xl border border-border bg-card px-4 py-3">
          <span className="text-sm text-muted-foreground">
            {changes} unsaved {changes === 1 ? "change" : "changes"}
          </span>
          <Button type="button" variant="outline" className="min-h-11 px-4" onClick={discard}>
            Discard
          </Button>
          <Button
            type="button"
            className="min-h-11 px-4"
            disabled={Boolean(error) || pending}
            onClick={save}
          >
            {pending ? "Saving…" : "Save changes"}
          </Button>
        </div>
      )}
    </div>
  );
}
