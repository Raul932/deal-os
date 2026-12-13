"use client";

import { Loader2, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ChipInput } from "@/components/ChipInput";
import { Button } from "@/components/ui/button";
import { ApiError, api, unwrap } from "@/lib/api";
import {
  actionErrorMessage,
  draftFromSuggestion,
  draftToCreate,
  emptyDraft,
  parseCooldown,
  type SponsorDraft,
  type Sponsor,
} from "@/lib/setup";
import { INPUT, LABEL } from "./styles";

type Phase = "idle" | "suggesting" | "failed" | "draft";

const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/**
 * Adds a sponsor: type a name, get the model's suggestion, check and edit it, save. The
 * brand is locked once the draft shows, because the suggested name variants include it.
 * With `initialBrand` (the Live URL Analyzer), the suggestion is asked for at once; with
 * `onSaved`, the caller handles the save instead of a page refresh.
 */
export function AddSponsor({
  knownCategories,
  initialBrand,
  onSaved,
}: {
  knownCategories: string[];
  initialBrand?: string;
  onSaved?: (sponsor: Sponsor) => void;
}) {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("idle");
  const [brand, setBrand] = useState(initialBrand ?? "");
  const [draft, setDraft] = useState<SponsorDraft | null>(null);
  const [suggested, setSuggested] = useState(false);
  const [cooldownText, setCooldownText] = useState("60");
  const [editingCooldown, setEditingCooldown] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const [categoryError, setCategoryError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const inFlight = useRef(false);
  const ids = { brand: useId(), category: useId(), categories: useId(), categoryError: useId(), cooldown: useId(), cooldownHint: useId() };

  function openDraft(next: SponsorDraft, fromSuggestion: boolean) {
    setDraft(next);
    setSuggested(fromSuggestion);
    setCooldownText(String(next.cooldownDays));
    setEditingCooldown(false);
    setCategoryError(null);
    setSaveError(null);
    setPhase("draft");
  }

  function reset() {
    setPhase("idle");
    setBrand("");
    setDraft(null);
    setSuggestError(null);
    setCategoryError(null);
    setSaveError(null);
    setEditingCooldown(false);
  }

  async function suggest() {
    const name = brand.trim();
    if (!name || inFlight.current) return;
    inFlight.current = true;
    setPhase("suggesting");
    setSuggestError(null);
    try {
      const s = await unwrap(api.POST("/api/sponsors/suggest", { body: { brand: name } }));
      openDraft(draftFromSuggestion(name, s), true);
    } catch (err) {
      setSuggestError(actionErrorMessage(err));
      setPhase("failed");
    } finally {
      inFlight.current = false;
    }
  }

  const autoSuggested = useRef(false);
  useEffect(() => {
    if (!initialBrand || autoSuggested.current) return;
    autoSuggested.current = true;
    void suggest();
    // Once, on mount: `suggest` reads the brand state, which starts as `initialBrand`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function onSuggest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (phase === "idle" || phase === "failed") void suggest();
  }

  const cooldown = parseCooldown(cooldownText);
  const body = draft && cooldown !== null ? draftToCreate({ ...draft, cooldownDays: cooldown }) : null;

  async function save() {
    if (!body || inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setCategoryError(null);
    setSaveError(null);
    try {
      const saved = await unwrap(api.POST("/api/sponsors", { body }));
      reset();
      if (onSaved) onSaved(saved);
      else router.refresh();
    } catch (err) {
      const message = actionErrorMessage(err);
      if (err instanceof ApiError && err.status === 422 && message.startsWith("Unknown category")) {
        setCategoryError(message);
      } else {
        setSaveError(message);
      }
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  const categoryHints = [...new Set([...knownCategories, ...(draft?.category ? [draft.category] : [])])];
  const update = (patch: Partial<SponsorDraft>) => setDraft((d) => (d ? { ...d, ...patch } : d));

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-border p-4">
      <form onSubmit={onSuggest} className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-56 flex-1 flex-col gap-2">
          <label htmlFor={ids.brand} className={LABEL}>
            Sponsor brand
          </label>
          <input
            id={ids.brand}
            type="text"
            value={brand}
            placeholder="e.g. Pepsi"
            readOnly={phase === "draft"}
            disabled={phase === "suggesting"}
            onChange={(e) => setBrand(e.target.value)}
            className={`${INPUT} read-only:bg-muted/40`}
          />
        </div>
        {phase === "idle" || phase === "suggesting" ? (
          <Button type="submit" className="min-h-11 gap-2 px-4" disabled={phase === "suggesting" || !brand.trim()}>
            {phase === "suggesting" ? (
              <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
            ) : (
              <Sparkles aria-hidden />
            )}
            {phase === "suggesting" ? "Suggesting…" : "Suggest details"}
          </Button>
        ) : null}
      </form>

      {phase === "suggesting" ? (
        <div aria-busy="true" aria-label="Loading suggestion" className="flex flex-col gap-3">
          <div className={`${block} h-11 w-full`} />
          <div className="flex gap-2">
            <div className={`${block} h-8 w-24 rounded-2xl`} />
            <div className={`${block} h-8 w-20 rounded-2xl`} />
            <div className={`${block} h-8 w-28 rounded-2xl`} />
          </div>
        </div>
      ) : null}

      {phase === "failed" ? (
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="text-sm text-destructive">
            {suggestError}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" className="min-h-11 px-4" onClick={() => void suggest()}>
              Retry
            </Button>
            <Button variant="ghost" className="min-h-11 px-4" onClick={() => openDraft(emptyDraft(brand), false)}>
              Fill in by hand
            </Button>
          </div>
        </div>
      ) : null}

      {phase === "draft" && draft ? (
        <div className="flex flex-col gap-5">
          <p className="text-sm text-muted-foreground">
            {suggested ? "Suggested details. Check them before saving." : "Fill in the details, then save."}
          </p>

          <div className="flex flex-col gap-2">
            <label htmlFor={ids.category} className={LABEL}>
              Category
            </label>
            <input
              id={ids.category}
              type="text"
              list={ids.categories}
              value={draft.category}
              aria-invalid={categoryError ? true : undefined}
              aria-describedby={categoryError ? ids.categoryError : undefined}
              onChange={(e) => {
                update({ category: e.target.value });
                setCategoryError(null);
              }}
              className={INPUT}
            />
            <datalist id={ids.categories}>
              {categoryHints.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
            {categoryError ? (
              <p id={ids.categoryError} role="alert" className="text-sm text-destructive">
                {categoryError}
              </p>
            ) : null}
          </div>

          <ChipInput label="Competitors" values={draft.competitors} onChange={(competitors) => update({ competitors })} />

          <div className="flex flex-col gap-2">
            <span className={LABEL} id={`${ids.cooldown}-label`}>
              Cooldown
            </span>
            {editingCooldown ? (
              <div className="flex flex-col gap-2">
                <input
                  id={ids.cooldown}
                  type="number"
                  min={0}
                  max={365}
                  step={1}
                  inputMode="numeric"
                  autoFocus
                  aria-label="Cooldown in days"
                  aria-invalid={cooldown === null ? true : undefined}
                  aria-describedby={cooldown === null ? ids.cooldownHint : undefined}
                  value={cooldownText}
                  onChange={(e) => setCooldownText(e.target.value)}
                  onBlur={() => {
                    if (cooldown !== null) setEditingCooldown(false);
                  }}
                  className={`${INPUT} w-32`}
                />
                {cooldown === null ? (
                  <p id={ids.cooldownHint} className="text-sm text-destructive">
                    Whole days, 0 to 365
                  </p>
                ) : null}
              </div>
            ) : (
              <button
                type="button"
                aria-label={`Cooldown: ${cooldown ?? cooldownText} days, edit`}
                onClick={() => setEditingCooldown(true)}
                className="inline-flex min-h-11 items-center self-start rounded-2xl border border-border bg-secondary px-4 text-sm text-secondary-foreground transition-colors hover:bg-secondary/80 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                {`${cooldown ?? cooldownText} days`}
              </button>
            )}
          </div>

          <ChipInput label="Name variants" values={draft.nameVariants} onChange={(nameVariants) => update({ nameVariants })} />

          {draft.adjacentCategories.length > 0 ? (
            <p className="text-sm text-muted-foreground">{`Adjacent: ${draft.adjacentCategories.join(", ")}`}</p>
          ) : null}

          {saveError ? (
            <p role="alert" className="text-sm text-destructive">
              {saveError}
            </p>
          ) : null}
          <div className="flex gap-2">
            <Button className="min-h-11 gap-2 px-4" disabled={saving || !body} onClick={() => void save()}>
              {saving ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : null}
              {saving ? "Saving…" : "Save sponsor"}
            </Button>
            <Button variant="ghost" className="min-h-11 px-4" disabled={saving} onClick={reset}>
              Discard
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
