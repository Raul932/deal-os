"use client";

import { ArrowRight, BookMarked, CircleAlert, FileUp, Loader2, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { Panel, Segmented } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import {
  AGE_BANDS,
  MAX_CREATORS_WANTED,
  briefErrorMessage,
  countryCode,
  creatorsWanted,
  formFromParse,
  missingToRun,
  parseBody,
  pdfProblem,
  runRequest,
  sharedCategory,
  withBrand,
  withCategory,
  withCompetitors,
  type AgeBand,
  type BriefForm,
  type ParsedBrief,
  type Sponsor,
} from "@/lib/brief-form";
import { categoryLabel } from "@/lib/creator-pricing";
import { FUNNEL_STAGES, STAGE_LABEL } from "@/lib/funnel";
import { OFFER_STEPS, streamRun, upsertStep, type RunEvent } from "@/lib/sse";
import { cn } from "@/lib/utils";
import { ChipInput } from "./ChipInput";
import { RunProgress } from "./RunProgress";

/** Whether a drag carries files (not text or a link). */
function hasFiles(event: React.DragEvent): boolean {
  return Array.from(event.dataTransfer.types ?? []).includes("Files");
}

/** Where a form opened filled came from: an offer to run again, or a Vault slot. */
export type BriefOrigin = { kind: "offer"; id: number } | { kind: "vault"; brand: string };

type Stage = "brief" | "parsed" | "running";

const STEP_OF: Record<Stage, string> = { brief: "Step 1 of 3", parsed: "Step 2 of 3", running: "Step 3 of 3" };

/**
 * Deal Room intake, in v0's three steps in one panel: paste a brief (or drop a PDF), check the
 * parsed form, run it and open the offer. `initialForm` opens on the form, already filled (an
 * offer's brief to run again, or a Vault slot's brand), with no parse; `origin` says which.
 */
export function BriefIntake({ initialForm, origin }: { initialForm?: BriefForm; origin?: BriefOrigin } = {}) {
  const [text, setText] = useState("");
  const [parsing, setParsing] = useState(false);
  // The PDF being read, shown while it parses.
  const [fileName, setFileName] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [parseError, setParseError] = useState<string | null>(null);
  const [form, setForm] = useState<BriefForm | null>(initialForm ?? null);
  // The form came from a parse here, not from `origin`.
  const [fromParse, setFromParse] = useState(false);
  // "Not stated" and "Best fits": on, the value is null and the field is locked.
  const [budgetUnstated, setBudgetUnstated] = useState(initialForm ? initialForm.brief.budget_eur == null : false);
  const [bestFits, setBestFits] = useState(false);
  const [catalog, setCatalog] = useState<Sponsor[] | null>(null);
  // The shared categories for the Category select; null until read (or when the read failed).
  const [categories, setCategories] = useState<string[] | null>(null);
  const [steps, setSteps] = useState<RunEvent[]>([]);
  const [running, setRunning] = useState(false);
  const [runFailed, setRunFailed] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  // A ref, not state: a double click must not start a second run before the re-render.
  const runningRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const parseAbortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  const briefId = useId();

  const stage: Stage = form === null ? "brief" : running || runFailed ? "running" : "parsed";

  // With cacheComponents a hidden page keeps its state, so leaving it must also release the
  // lock and the steps: coming back (or Back from the offer) shows a fresh, usable form.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      parseAbortRef.current?.abort();
      setParsing(false);
      setFileName(null);
      setDragging(false);
      runningRef.current = false;
      setRunning(false);
      setRunFailed(false);
      setRunError(null);
      setSteps([]);
    },
    [],
  );

  // A form opened filled was never parsed: read the categories and the catalog for it
  // (the catalog so that a changed brand still brings its competitors and category).
  const opensFilled = initialForm !== undefined;
  useEffect(() => {
    if (!opensFilled) return;
    const controller = new AbortController();
    void Promise.allSettled([
      unwrap(api.GET("/api/categories", { signal: controller.signal })),
      unwrap(api.GET("/api/sponsors", { params: { query: { include_market: true } }, signal: controller.signal })),
    ]).then(([names, sponsors]) => {
      if (controller.signal.aborted) return;
      if (names.status === "fulfilled") setCategories(names.value);
      if (sponsors.status === "fulfilled") setCatalog(sponsors.value);
    });
    return () => controller.abort();
  }, [opensFilled]);

  async function run() {
    if (!form || runningRef.current || missingToRun(form, categories) !== null) return;
    runningRef.current = true;
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setRunFailed(false);
    setRunError(null);
    setSteps([]);
    try {
      const offerId = await streamRun("/api/briefs/run", {
        body: runRequest(form),
        onEvent: (event) => setSteps((current) => upsertStep(current, event)),
        signal: controller.signal,
      });
      // Stay locked: the console is leaving for the offer.
      router.push(`/offers/${offerId}`);
    } catch (error) {
      if (controller.signal.aborted) return;
      const message = briefErrorMessage(error);
      // A failure can arrive with no event for the step that was running: stop its spinner.
      setSteps((current) =>
        current.map((step) =>
          step.status === "running" ? { ...step, status: "error", detail: step.detail ?? message } : step,
        ),
      );
      setRunError(message);
      setRunFailed(true);
      runningRef.current = false;
      setRunning(false);
    }
  }

  /** From the parsed form back to the brief box, with the typed text kept. */
  function backToBrief() {
    setForm(null);
    setParseError(null);
  }

  /** From a failed run back to the form, as it was. */
  function backToForm() {
    setRunFailed(false);
    setRunError(null);
    setSteps([]);
  }

  /** Parses the pasted text, or a PDF on its own (the pasted text is cleared) when one is given. */
  async function parse(file: File | null = null) {
    if (parsing || running) {
      if (file) setParseError("Wait for the current brief to finish before adding another");
      return;
    }
    const problem = file ? pdfProblem(file) : null;
    if (problem) {
      setParseError(problem);
      return;
    }
    const controller = new AbortController();
    parseAbortRef.current = controller;
    setParsing(true);
    setFileName(file?.name ?? null);
    setParseError(null);
    // A dropped or chosen PDF is the whole brief: the backend would join it with any text, so
    // an earlier paste must not ride along.
    const sent = file ? "" : text;
    if (file) setText("");
    const body = parseBody(sent, file);
    const [parsed, sponsors, names] = await Promise.allSettled([
      unwrap(
        api.POST("/api/briefs/parse", {
          // The endpoint is multipart; openapi-fetch passes FormData through untouched.
          body: { text: sent },
          bodySerializer: () => body,
          signal: controller.signal,
        }),
      ),
      unwrap(api.GET("/api/sponsors", { params: { query: { include_market: true } }, signal: controller.signal })),
      unwrap(api.GET("/api/categories", { signal: controller.signal })),
    ]);
    // The page went away mid-parse: the cleanup already reset the state.
    if (controller.signal.aborted) return;
    setParsing(false);
    setFileName(null);
    if (parsed.status === "rejected") {
      setParseError(briefErrorMessage(parsed.reason));
      return;
    }
    const nextCatalog = sponsors.status === "fulfilled" ? sponsors.value : null;
    setCatalog(nextCatalog);
    // A failed read keeps the categories read before, if any.
    if (names.status === "fulfilled") setCategories(names.value);
    setBudgetUnstated(parsed.value.budget_eur == null);
    setBestFits(false);
    setFromParse(true);
    setForm(formFromParse(parsed.value, nextCatalog));
  }

  const editBrief = (patch: Partial<ParsedBrief>) =>
    setForm((current) => (current ? { ...current, brief: { ...current.brief, ...patch } } : current));

  const brand = form?.brief.brand?.trim() || "this brand";
  let title: string;
  if (stage === "brief") title = parsing ? (fileName ? `Reading ${fileName}…` : "Reading the brief…") : "New brief";
  else if (stage === "parsed") title = "Parsed brief";
  else title = runFailed ? "Run failed" : `Building offer for ${brand}`;

  let note = "Parsed from brief · check and edit before running";
  if (!fromParse && origin?.kind === "offer") note = `Brief of offer #${origin.id} · check and edit before running`;
  if (!fromParse && origin?.kind === "vault") note = `New brief for ${origin.brand} · check and edit before running`;

  return (
    <Panel className="relative overflow-hidden">
      <div className="flex items-center justify-between border-b border-border px-5 py-3">
        <div className="flex min-w-0 items-center gap-2 text-sm">
          <span
            className={cn(
              "size-2 shrink-0 rounded-full",
              runFailed ? "bg-block" : running ? "animate-pulse-dot bg-primary" : "bg-clean",
            )}
            aria-hidden
          />
          <span className="truncate font-medium">{title}</span>
        </div>
        <span className="num shrink-0 text-xs text-muted-foreground">{STEP_OF[stage]}</span>
      </div>

      <div className="p-5 md:p-6">
        {stage === "brief" && (
          <section
            onDragOver={(event) => {
              // Only file drags: text dragged into the textarea keeps its default insert.
              if (!hasFiles(event)) return;
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              if (!hasFiles(event)) return;
              // Always, so the browser never opens a PDF dropped here, even while busy.
              event.preventDefault();
              setDragging(false);
              const file = event.dataTransfer.files[0];
              if (file) void parse(file);
            }}
            className={cn(
              "flex flex-col gap-4 rounded-lg transition",
              dragging && "ring-2 ring-primary ring-offset-4 ring-offset-card",
            )}
          >
            <label htmlFor={briefId} className="sr-only">
              Brief
            </label>
            <textarea
              id={briefId}
              value={text}
              onChange={(event) => setText(event.target.value)}
              disabled={parsing || running}
              rows={6}
              placeholder="Paste a brand brief, an email thread or meeting notes. Or drop a PDF here."
              className="w-full resize-none bg-transparent text-lg leading-relaxed outline-none placeholder:text-muted-foreground/50 disabled:opacity-50 md:text-xl"
            />
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap gap-2">
                <label
                  className={cn(
                    "inline-flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-border px-3 py-2 text-sm text-muted-foreground transition hover:border-primary/50 hover:text-foreground",
                    "has-focus-visible:ring-2 has-focus-visible:ring-ring has-disabled:pointer-events-none has-disabled:opacity-50",
                  )}
                >
                  <FileUp className="size-4" aria-hidden />
                  Drop or choose a PDF
                  <input
                    type="file"
                    accept="application/pdf,.pdf"
                    aria-label="Choose PDF"
                    className="sr-only"
                    disabled={parsing || running}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      // Cleared, so choosing the same file again fires a change.
                      event.target.value = "";
                      if (file) void parse(file);
                    }}
                  />
                </label>
              </div>
              <Button
                size="lg"
                className="h-11 gap-2 px-6 text-base"
                disabled={!text.trim() || parsing || running}
                onClick={() => void parse()}
              >
                {parsing && <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />}
                {parsing ? "Parsing" : "Parse"}
              </Button>
            </div>
            {parseError ? <ErrorNote message={parseError} /> : null}
          </section>
        )}

        {stage === "parsed" && form && (
          <BriefFields
            form={form}
            note={note}
            categories={categories}
            budgetUnstated={budgetUnstated}
            bestFits={bestFits}
            onBack={backToBrief}
            onRun={() => void run()}
            onBudgetUnstated={(on) => {
              setBudgetUnstated(on);
              if (on) editBrief({ budget_eur: null });
            }}
            onBestFits={(on) => {
              setBestFits(on);
              if (on) editBrief({ creators_wanted: null });
            }}
            onBrand={(next) => setForm((current) => (current ? withBrand(current, next, catalog) : current))}
            onCategory={(category) => setForm((current) => (current ? withCategory(current, category) : current))}
            onBrief={editBrief}
            onCompetitors={(values) => setForm((current) => (current ? withCompetitors(current, values) : current))}
          />
        )}

        {stage === "running" && (
          <div className="grid gap-8 md:grid-cols-[1fr_1.3fr]">
            <div className="flex flex-col gap-3">
              <p className="num text-xs tracking-widest text-primary uppercase">Live</p>
              <h2 className="text-2xl font-semibold tracking-tight text-balance break-words">
                Building a brand-safe offer for {brand}
              </h2>
              <p className="leading-relaxed text-muted-foreground">
                Every creator is checked against the brand-safety ledger before it is priced. The offer opens when the
                run finishes.
              </p>
              {runError ? <ErrorNote message={runError} /> : null}
              {runFailed ? (
                <Button variant="outline" className="h-10 w-fit px-4" onClick={backToForm}>
                  Back to the brief
                </Button>
              ) : null}
            </div>
            <RunProgress steps={steps} order={OFFER_STEPS} />
          </div>
        )}
      </div>
    </Panel>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <p role="alert" className="flex items-start gap-2 rounded-lg bg-destructive/10 px-3 py-2.5 text-sm text-destructive">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      {message}
    </p>
  );
}

const SOURCE_NOTE: Record<BriefForm["competitorSource"], (form: BriefForm) => string> = {
  catalog: (form) =>
    `From your catalog (${form.catalogBrand ?? ""})` +
    (form.catalogCooldownDays != null ? ` · ${form.catalogCooldownDays}-day cooldown` : ""),
  "not-in-catalog": (form) => `${form.brief.brand?.trim() || "This brand"} is not in your catalog: add competitors`,
  "catalog-unavailable": () => "Catalog unavailable: the run will use the catalog",
};

interface BriefFieldsProps {
  form: BriefForm;
  /** The line above the fields: where the brief came from. */
  note: string;
  /** The shared categories; null until read, or when reading them failed. */
  categories: readonly string[] | null;
  budgetUnstated: boolean;
  bestFits: boolean;
  onBack: () => void;
  onRun: () => void;
  onBudgetUnstated: (on: boolean) => void;
  onBestFits: (on: boolean) => void;
  onBrand: (brand: string) => void;
  onCategory: (category: string | null) => void;
  onBrief: (patch: Partial<ParsedBrief>) => void;
  onCompetitors: (values: string[]) => void;
}

/** The parsed brief, as v0's `parsed-brief.tsx`. */
function BriefFields({
  form,
  note,
  categories,
  budgetUnstated,
  bestFits,
  onBack,
  onRun,
  onBudgetUnstated,
  onBestFits,
  onBrand,
  onCategory,
  onBrief,
  onCompetitors,
}: BriefFieldsProps) {
  const brandId = useId();
  const budgetId = useId();
  const categoryId = useId();
  const timelineId = useId();
  const wantedId = useId();
  const { brief } = form;
  // Without the shared list, the brief's own category is the only option, so it still shows.
  const options = categories ?? (brief.category ? [brief.category] : []);
  const category = categories ? (sharedCategory(brief.category, categories) ?? "") : (brief.category ?? "");
  const missing = missingToRun(form, categories);

  const toggleBand = (band: AgeBand) => {
    const on = brief.target_age_bands.includes(band);
    const bands = on ? brief.target_age_bands.filter((b) => b !== band) : [...brief.target_age_bands, band];
    onBrief({ target_age_bands: AGE_BANDS.filter((b) => bands.includes(b)) });
  };

  const ready = [
    brief.brand?.trim() ?? "",
    categoryLabel(category),
    brief.target_age_bands.join(", ") || "all ages",
    brief.target_countries.join(", ") || "all countries",
  ].join(" · ");

  return (
    <section aria-label="Parsed brief" className="flex animate-rise flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Sparkles className="size-4 text-primary" aria-hidden />
          {note}
        </div>
        <button type="button" onClick={onBack} className="text-sm text-muted-foreground hover:text-foreground">
          Back to brief
        </button>
      </div>

      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
        <Field label="Brand" htmlFor={brandId}>
          <input
            id={brandId}
            type="text"
            value={brief.brand ?? ""}
            onChange={(event) => onBrand(event.target.value)}
            className={INPUT}
          />
        </Field>
        <Field label="Budget €" htmlFor={budgetId}>
          <div className="flex gap-2">
            <input
              id={budgetId}
              type="number"
              min={0}
              step="any"
              inputMode="decimal"
              value={budgetUnstated ? "" : (brief.budget_eur ?? "")}
              placeholder="Not stated"
              disabled={budgetUnstated}
              onChange={(event) => {
                const value = event.target.valueAsNumber;
                onBrief({ budget_eur: Number.isFinite(value) ? value : null });
              }}
              className={cn(INPUT, "num")}
            />
            <ToggleChip on={budgetUnstated} onClick={() => onBudgetUnstated(!budgetUnstated)}>
              Not stated
            </ToggleChip>
          </div>
        </Field>
        <Field label="Timeline" htmlFor={timelineId}>
          <input
            id={timelineId}
            type="text"
            value={brief.timeline ?? ""}
            placeholder="Not stated"
            onChange={(event) => onBrief({ timeline: event.target.value === "" ? null : event.target.value })}
            className={INPUT}
          />
        </Field>
        <Field label="Creators wanted" htmlFor={wantedId}>
          <div className="flex gap-2">
            <input
              id={wantedId}
              type="number"
              min={1}
              max={MAX_CREATORS_WANTED}
              step={1}
              inputMode="numeric"
              value={bestFits ? "" : (brief.creators_wanted ?? "")}
              placeholder="Best fits"
              disabled={bestFits}
              onChange={(event) => onBrief({ creators_wanted: creatorsWanted(event.target.value) })}
              className={cn(INPUT, "num")}
            />
            <ToggleChip on={bestFits} onClick={() => onBestFits(!bestFits)}>
              Best fits
            </ToggleChip>
          </div>
        </Field>
      </div>

      <div className="flex flex-col gap-2">
        <label htmlFor={categoryId} className="text-xs font-medium text-muted-foreground">
          Category{" "}
          <span aria-hidden className="text-block">
            *
          </span>
        </label>
        <select
          id={categoryId}
          value={category}
          required
          onChange={(event) => onCategory(event.target.value || null)}
          className={cn(INPUT, "md:w-72 [&_option]:bg-popover", category === "" && "text-muted-foreground")}
        >
          <option value="">Pick a category</option>
          {options.map((name) => (
            <option key={name} value={name}>
              {categoryLabel(name)}
            </option>
          ))}
        </select>
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <span className="text-xs font-medium text-muted-foreground">Funnel stage</span>
          <Segmented
            label="Funnel stage"
            value={brief.objective_stage ?? null}
            onChange={(stage) => onBrief({ objective_stage: stage })}
            options={FUNNEL_STAGES.map((stage) => ({ value: stage, label: STAGE_LABEL[stage] }))}
          />
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-xs font-medium text-muted-foreground">Age bands</span>
          <div className="flex flex-wrap gap-1.5">
            {AGE_BANDS.map((band) => (
              <ToggleChip key={band} on={brief.target_age_bands.includes(band)} onClick={() => toggleBand(band)} mono>
                {band}
              </ToggleChip>
            ))}
          </div>
        </div>
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        <ChipInput
          label="Countries"
          values={brief.target_countries}
          onChange={(values) => onBrief({ target_countries: values })}
          normalize={countryCode}
          invalidHint="Use a two-letter country code, like RO"
          placeholder="Add a country code"
        />
        <ChipInput
          label="Objectives"
          values={brief.objectives}
          onChange={(values) => onBrief({ objectives: values })}
          commaSeparates={false}
        />
        <ChipInput
          label="Mandatory messages"
          values={brief.mandatory_messages}
          onChange={(values) => onBrief({ mandatory_messages: values })}
          commaSeparates={false}
          tone="primary"
        />
        <ChipInput
          label="Exclusions"
          values={brief.exclusions}
          onChange={(values) => onBrief({ exclusions: values })}
          commaSeparates={false}
        />
        <div className="md:col-span-2">
          <ChipInput
            label="Competitors"
            values={form.competitors}
            onChange={onCompetitors}
            tone="block"
            placeholder="Add a competitor"
            note={
              <span className="inline-flex items-center gap-1.5">
                <BookMarked className="size-3.5" aria-hidden />
                {form.competitorsEdited ? "Edited by you" : SOURCE_NOTE[form.competitorSource](form)}
              </span>
            }
          />
        </div>
      </div>

      <div className="flex flex-col-reverse items-stretch justify-between gap-3 border-t border-border pt-5 sm:flex-row sm:items-center">
        <p className={cn("text-sm", missing ? "text-warn" : "text-muted-foreground")} role="status">
          {missing ?? `Ready: ${ready}`}
        </p>
        <Button size="lg" className="h-11 gap-2 px-6 text-base" disabled={missing !== null} onClick={onRun}>
          Run <ArrowRight className="size-4" aria-hidden />
        </Button>
      </div>
    </section>
  );
}

function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      {children}
    </div>
  );
}

function ToggleChip({
  on,
  onClick,
  children,
  mono,
}: {
  on: boolean;
  onClick: () => void;
  children: React.ReactNode;
  mono?: boolean;
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cn(
        "h-10 shrink-0 rounded-lg px-3 text-sm ring-1 transition",
        mono && "num",
        on
          ? "bg-primary/15 text-primary ring-primary/40"
          : "bg-transparent text-muted-foreground ring-border hover:text-foreground",
      )}
    >
      {children}
    </button>
  );
}

// v0 `ui/input.tsx` at `h-10`, as v0's parsed brief sizes it.
const INPUT =
  "h-10 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80";
