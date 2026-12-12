"use client";

import { Loader2, ScanText } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { CreatorAvatar } from "@/components/CreatorAvatar";
import { ErrorNote } from "@/components/BriefIntake";
import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import type { CreatorSummary } from "@/lib/creators";
import {
  canAnalyze,
  emptyIntake,
  missingFields,
  missingHint,
  nextTitle,
  PRODUCTION_TYPES,
  productionFormData,
  titleFromFileName,
  type IntakeForm,
} from "@/lib/script-intake";
import { ENTITY_KINDS, type Entity } from "@/lib/setup";
import { streamRun, upsertStep, type RunEvent } from "@/lib/sse";
import { cn } from "@/lib/utils";
import { ScriptDropzone } from "./ScriptDropzone";

type Phase = "idle" | "uploading" | "analyzing";

const kindLabel = (kind: Entity["kind"]) => ENTITY_KINDS.find((k) => k.value === kind)?.label ?? kind;

/**
 * Script-to-Sponsors intake: the script, what it is, who makes it, its budget and its roster
 * cast. Analyze uploads the production, streams the analysis and opens its results.
 */
export function ScriptIntake({ entities, roster }: { entities: Entity[]; roster: CreatorSummary[] }) {
  const [form, setForm] = useState<IntakeForm>(() => emptyIntake(entities));
  const [phase, setPhase] = useState<Phase>("idle");
  const [steps, setSteps] = useState<RunEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  // A ref, not state: a double click must not upload twice before the re-render.
  const busyRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  const titleId = useId();
  const madeById = useId();
  const budgetId = useId();
  const hintId = useId();

  // Leaving the page cancels the analysis and releases the lock (see BriefIntake).
  useEffect(
    () => () => {
      abortRef.current?.abort();
      busyRef.current = false;
      setPhase("idle");
      setSteps([]);
    },
    [],
  );

  const busy = phase !== "idle";
  const missing = missingFields(form);
  const edit = (patch: Partial<IntakeForm>) => setForm((current) => ({ ...current, ...patch }));

  async function analyze() {
    if (busyRef.current || !canAnalyze(form)) return;
    busyRef.current = true;
    const controller = new AbortController();
    abortRef.current = controller;
    setError(null);
    setSteps([]);
    setPhase("uploading");
    try {
      const body = productionFormData(form);
      const { production_id } = await unwrap(
        api.POST("/api/productions", {
          // Multipart: openapi-fetch sends the FormData from bodySerializer untouched. The body
          // object only satisfies the generated type.
          body: {
            file: "",
            title: form.title.trim(),
            type: form.type ?? "film",
            budget_eur: form.budget ?? 0,
            entity_id: form.entityId,
            cast: String(body.get("cast")),
          },
          bodySerializer: () => body,
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      setPhase("analyzing");
      await streamRun("/api/productions/{production_id}/analyze", {
        params: { path: { production_id } },
        onEvent: (event) => setSteps((current) => upsertStep(current, event)),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      // The stub's result_id is always 1: the upload's ID is the production that was made.
      router.push(`/script-to-sponsors/${production_id}`);
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = briefErrorMessage(err);
      setSteps((current) =>
        current.map((step) => (step.status === "running" ? { ...step, status: "error", detail: message } : step)),
      );
      setError(message);
      busyRef.current = false;
      setPhase("idle");
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-8">
      <fieldset disabled={busy} className="flex flex-col gap-6">
        <legend className="sr-only">Production</legend>
        <ScriptDropzone
          file={form.file}
          disabled={busy}
          onFile={(file) =>
            setForm((current) => ({
              ...current,
              file,
              title: file
                ? nextTitle(current.title, current.file?.name ?? null, file.name)
                : // Remove clears only a title filled from the removed file, never a typed one.
                  current.file && current.title === titleFromFileName(current.file.name)
                  ? ""
                  : current.title,
            }))
          }
        />

        <div className="flex flex-col gap-2">
          <label htmlFor={titleId} className="text-sm font-medium">
            Title
          </label>
          <input
            id={titleId}
            type="text"
            value={form.title}
            placeholder="e.g. Weekend la mare"
            onChange={(event) => edit({ title: event.target.value })}
            className={INPUT}
          />
        </div>

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">Type</legend>
          <div className="flex flex-wrap gap-2">
            {PRODUCTION_TYPES.map((t) => (
              <button
                key={t.value}
                type="button"
                aria-pressed={form.type === t.value}
                onClick={() => edit({ type: t.value })}
                className={cn(CHIP, form.type === t.value ? CHIP_ON : CHIP_OFF)}
              >
                {t.label}
              </button>
            ))}
          </div>
        </fieldset>

        <div className="grid gap-6 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            {entities.length > 0 ? (
              <>
                <label htmlFor={madeById} className="text-sm font-medium">
                  Made by
                </label>
                <select
                  id={madeById}
                  value={form.entityId ?? ""}
                  onChange={(event) => edit({ entityId: event.target.value ? Number(event.target.value) : null })}
                  className={cn(INPUT, "bg-background")}
                >
                  <option value="">Choose…</option>
                  {entities.map((e) => (
                    <option key={e.id} value={e.id}>
                      {`${e.name} · ${kindLabel(e.kind)}`}
                    </option>
                  ))}
                </select>
              </>
            ) : (
              <>
                <span className="text-sm font-medium">Made by</span>
                <Link href="/setup" className={SETUP_LINK}>
                  Add an own brand in Setup
                </Link>
              </>
            )}
          </div>
          <div className="flex flex-col gap-2">
            <label htmlFor={budgetId} className="text-sm font-medium">
              Budget (€)
            </label>
            <input
              id={budgetId}
              type="number"
              min={0}
              step="any"
              inputMode="decimal"
              value={form.budget ?? ""}
              placeholder="e.g. 250000"
              onChange={(event) => {
                const value = event.target.valueAsNumber;
                edit({ budget: Number.isFinite(value) ? value : null });
              }}
              className={INPUT}
            />
          </div>
        </div>

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">Cast</legend>
          {roster.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {roster.map((c) => {
                const on = form.castIds.includes(c.id);
                return (
                  <button
                    key={c.id}
                    type="button"
                    aria-pressed={on}
                    onClick={() =>
                      edit({ castIds: on ? form.castIds.filter((id) => id !== c.id) : [...form.castIds, c.id] })
                    }
                    className={cn(CHIP, "gap-2 pl-1.5", on ? CHIP_ON : CHIP_OFF)}
                  >
                    <CreatorAvatar name={c.name} src={c.avatar_url} size="sm" />
                    {c.name}
                  </button>
                );
              })}
            </div>
          ) : (
            <Link href="/setup" className={SETUP_LINK}>
              No roster creators yet: add them in Setup
            </Link>
          )}
        </fieldset>
      </fieldset>

      <section aria-label="Analyze" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <Button
            className="min-h-11 gap-2 px-6"
            disabled={busy || !canAnalyze(form)}
            aria-describedby={!busy && missing.length > 0 ? hintId : undefined}
            onClick={analyze}
          >
            {busy ? (
              <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
            ) : (
              <ScanText aria-hidden />
            )}
            {phase === "uploading" ? "Uploading…" : phase === "analyzing" ? "Analyzing" : "Analyze"}
          </Button>
          {!busy && missing.length > 0 ? (
            <span id={hintId} className="text-sm text-muted-foreground">
              {missingHint(missing)}
            </span>
          ) : null}
        </div>
        {error ? <ErrorNote message={error} /> : null}
        <RunProgress steps={steps} />
      </section>
    </div>
  );
}

const INPUT =
  "h-11 w-full rounded-lg border border-input bg-transparent px-3 text-sm placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50";
const CHIP =
  "inline-flex min-h-11 items-center rounded-full border px-4 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50";
const CHIP_ON = "border-primary bg-primary text-primary-foreground";
const CHIP_OFF = "border-border bg-transparent text-muted-foreground hover:bg-muted hover:text-foreground";
const SETUP_LINK =
  "inline-flex min-h-11 items-center text-sm font-medium text-primary underline-offset-4 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none";
