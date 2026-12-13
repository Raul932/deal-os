"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";

import { Segmented } from "@/components/bits";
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
  "num rounded-md bg-muted px-2 py-1 outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring aria-invalid:ring-2 aria-invalid:ring-block";

const KINDS: readonly RuleKind[] = ["default", "own", "never"];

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
  title,
}: {
  creator: CreatorSummary;
  initial: CreatorPricing;
  onSaved?(creator: CreatorSummary): void;
  /** The section's heading, drawn left of the fee / CPM switch (the profile's "Pricing"). */
  title?: ReactNode;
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

  const base = error ? "—" : view.base_eur == null ? "No views yet" : money(view.base_eur);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {title}
        <Segmented
          label="Price starts from"
          size="sm"
          value={draft.mode}
          onChange={(mode) => edit((d) => ({ ...d, mode }))}
          options={[
            { value: "premium", label: "Fixed base fee" },
            { value: "cpm", label: "Views × CPM" },
          ]}
        />
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        {premium ? (
          <span className="flex items-center gap-2">
            <label htmlFor={ids.fee} className="text-muted-foreground">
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
              className={cn(FIELD, "w-28 text-sm")}
            />
          </span>
        ) : (
          <span className="flex items-center gap-2">
            <label htmlFor={ids.cpm} className="text-muted-foreground">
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
              className={cn(FIELD, "w-28 text-sm")}
            />
          </span>
        )}
        <p className="sm:ml-auto">
          {premium ? "Base fee" : "Base price"}{" "}
          <span key={base} className="num inline-block animate-rise text-xl font-semibold">
            {base}
          </span>
        </p>
      </div>

      {view.base_eur == null && !premium && (
        <p className="text-xs text-muted-foreground">
          Prices show once the creator&apos;s views are indexed, or with a fixed base fee.
        </p>
      )}

      <div className="overflow-hidden rounded-xl border border-border">
        <table className="w-full text-sm">
          <thead className="sr-only">
            <tr>
              <th scope="col">Category</th>
              <th scope="col">Rule</th>
              <th scope="col">{creator.name}&apos;s price</th>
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
                  <th scope="row" className="w-28 p-3 text-left font-normal">
                    {label}
                  </th>
                  <td className="p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label={`Rule for ${label}`}
                        value={kind}
                        onChange={(e) => {
                          const next = KINDS.find((k) => k === e.target.value);
                          if (next) setRule(category, next, defaultFactor);
                        }}
                        className={cn(FIELD, "text-xs")}
                      >
                        <option value="default" className="bg-popover">
                          Default (× {defaultFactor})
                        </option>
                        <option value="own" className="bg-popover">
                          Own
                        </option>
                        <option value="never" className="bg-popover">
                          Never
                        </option>
                      </select>
                      {rule?.kind === "own" && (
                        <input
                          type="text"
                          inputMode="decimal"
                          aria-label={`Own multiplier for ${label}`}
                          aria-describedby={error ? ids.error : undefined}
                          value={rule.own}
                          onChange={(e) => setOwn(category, e.target.value)}
                          className={cn(FIELD, "w-16 text-xs")}
                        />
                      )}
                    </div>
                  </td>
                  <td className="num p-3 text-right">
                    {kind === "never" ? (
                      <span className="text-xs text-muted-foreground">Left out of offers</span>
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
                  <th scope="row" className="w-28 p-3 text-left font-normal">
                    {label}
                    <span className="block text-xs text-muted-foreground">Unknown category</span>
                  </th>
                  <td className="p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        aria-label={`Remove rule for ${label}`}
                        onClick={() => setRule(category, "default", 1)}
                        className={cn(FIELD, "text-xs text-muted-foreground hover:text-foreground")}
                      >
                        Remove
                      </button>
                      <span className="num text-xs text-muted-foreground">
                        {rule?.kind === "own" ? `× ${rule.own}` : "No ads"}
                      </span>
                    </div>
                  </td>
                  <td className="num p-3 text-right text-muted-foreground">—</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1.5 rounded-lg bg-muted px-2.5 py-1.5 text-sm">
          <label htmlFor={ids.add} className="text-muted-foreground">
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
            className="bg-transparent outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          >
            <option value="" className="bg-popover">
              Add a category
            </option>
            {addable.map((c) => (
              <option key={c} value={c} className="bg-popover">
                {categoryLabel(c)}
              </option>
            ))}
          </select>
        </div>
        <span className="num text-xs text-muted-foreground">
          All other categories × {view.other_factor}. Ecosystem partners × {view.partner_factor}.
        </span>
      </div>

      {error && (
        <p id={ids.error} className="text-xs text-block">
          {error}
        </p>
      )}
      {previewError && !error && (
        <p className="text-xs text-block">Prices could not be updated: {previewError}</p>
      )}
      {saveError && (
        <p role="alert" className="text-xs text-block">
          {saveError}
        </p>
      )}
      {notice && changes === 0 && (
        <p role="status" className="text-xs text-muted-foreground">
          {notice}
        </p>
      )}

      {changes > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="num text-xs text-warn">
            {changes} unsaved {changes === 1 ? "change" : "changes"}
          </span>
          <Button type="button" size="sm" variant="ghost" onClick={discard}>
            Discard
          </Button>
          <Button type="button" size="sm" disabled={Boolean(error) || pending} onClick={save}>
            {pending ? "Saving…" : "Save changes"}
          </Button>
        </div>
      )}
    </div>
  );
}
