"use client";

import { BookOpen, CircleAlert, FileUp, Loader2, Play, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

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
  objectiveStage,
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
import { FUNNEL_STAGES, STAGE_LABEL, STAGE_NOT_SET } from "@/lib/funnel";
import { streamRun, upsertStep, type RunEvent } from "@/lib/sse";
import { cn } from "@/lib/utils";
import { ChipInput } from "./ChipInput";
import { RunProgress } from "./RunProgress";

/** Whether a drag carries files (not text or a link). */
function hasFiles(event: React.DragEvent): boolean {
  return Array.from(event.dataTransfer.types ?? []).includes("Files");
}

/**
 * Deal Room intake: paste a brief, parse it into an editable form, run it, open the offer.
 * `initialForm` opens the form already filled (an offer's brief, to run again) with no parse.
 */
export function BriefIntake({ initialForm }: { initialForm?: BriefForm } = {}) {
  const [text, setText] = useState("");
  // Two rows above the deal history until the user writes in it.
  const [focused, setFocused] = useState(false);
  const expanded = focused || text !== "";
  const [parsing, setParsing] = useState(false);
  // The PDF being read, shown while it parses.
  const [fileName, setFileName] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [form, setForm] = useState<BriefForm | null>(initialForm ?? null);
  const [catalog, setCatalog] = useState<Sponsor[] | null>(null);
  // The shared categories for the Category select; null until read (or when the read failed).
  const [categories, setCategories] = useState<string[] | null>(null);
  const [steps, setSteps] = useState<RunEvent[]>([]);
  // When each step first reported running (performance.now()), and how long each took.
  const startedRef = useRef<Record<string, number>>({});
  const [durations, setDurations] = useState<Record<string, number>>({});
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  // A ref, not state: a double click must not start a second run before the re-render.
  const runningRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const parseAbortRef = useRef<AbortController | null>(null);
  const router = useRouter();
  const briefId = useId();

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
      setSteps([]);
      setDurations({});
    },
    [],
  );

  // A form opened from an offer was never parsed: read the categories and the catalog for it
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

  function track(event: RunEvent) {
    const now = performance.now();
    const started = startedRef.current;
    if (event.status === "running" && started[event.step] === undefined) started[event.step] = now;
    const start = started[event.step];
    if (event.status === "done" && start !== undefined) {
      setDurations((current) => ({ ...current, [event.step]: now - start }));
    }
    setSteps((current) => upsertStep(current, event));
  }

  async function run() {
    if (!form || runningRef.current || missingToRun(form, categories) !== null) return;
    runningRef.current = true;
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setRunError(null);
    setSteps([]);
    startedRef.current = {};
    setDurations({});
    try {
      const offerId = await streamRun("/api/briefs/run", {
        body: runRequest(form),
        onEvent: track,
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
      runningRef.current = false;
      setRunning(false);
    }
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
    setForm(formFromParse(parsed.value, nextCatalog));
  }

  const missing = form ? missingToRun(form, categories) : null;

  const editBrief = (patch: Partial<ParsedBrief>) =>
    setForm((current) => (current ? { ...current, brief: { ...current.brief, ...patch } } : current));

  return (
    <div className="flex flex-col gap-8">
      <section
        className="flex max-w-3xl flex-col gap-3"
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
      >
        <label htmlFor={briefId} className="text-sm font-medium">
          Brief
        </label>
        <textarea
          id={briefId}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          disabled={parsing || running}
          rows={expanded ? 8 : 2}
          placeholder="Paste the brand's brief (brand, budget, audience, exclusions), or drop a PDF here…"
          className={cn(
            dragging && "ring-2 ring-ring",
            expanded && "min-h-40",
            "w-full resize-y rounded-xl border border-input bg-transparent px-4 py-3 text-sm leading-relaxed placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50",
          )}
        />
        <div className="flex items-center gap-3">
          <Button
            variant={form ? "outline" : "default"}
            className="min-h-11 gap-2 px-5"
            disabled={!text.trim() || parsing || running}
            onClick={() => void parse()}
          >
            {parsing ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Search aria-hidden />}
            Parse
          </Button>
          <Button
            variant="outline"
            className="min-h-11 gap-2 px-5"
            disabled={parsing || running}
            onClick={() => fileInput.current?.click()}
          >
            <FileUp aria-hidden />
            Choose PDF
          </Button>
          <input
            ref={fileInput}
            type="file"
            accept="application/pdf,.pdf"
            aria-label="Choose PDF"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              // Cleared, so choosing the same file again fires a change.
              event.target.value = "";
              if (file) void parse(file);
            }}
          />
          {parsing ? (
            <span className="text-sm text-muted-foreground">
              {fileName ? `Reading ${fileName}…` : "Reading the brief…"}
            </span>
          ) : null}
        </div>
        {parseError ? <ErrorNote message={parseError} /> : null}
      </section>

      {form ? (
        // On wide screens the run and its timeline sit beside the form they come from.
        <div className="grid max-w-6xl gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(18rem,22rem)] lg:items-start">
          <BriefFields
            form={form}
            categories={categories}
            disabled={running}
            onBrand={(brand) => setForm((current) => (current ? withBrand(current, brand, catalog) : current))}
            onCategory={(category) => setForm((current) => (current ? withCategory(current, category) : current))}
            onBrief={editBrief}
            onCompetitors={(values) => setForm((current) => (current ? withCompetitors(current, values) : current))}
          />

          <section aria-label="Run" className="flex flex-col gap-4 lg:sticky lg:top-6">
            <div className="flex flex-wrap items-center gap-3">
              <Button className="min-h-11 gap-2 px-6" disabled={running || missing !== null} onClick={run}>
                {running ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Play aria-hidden />}
                {running ? "Running" : "Run"}
              </Button>
              {missing ? <span className="text-sm text-muted-foreground">{missing}</span> : null}
            </div>
            {runError ? <ErrorNote message={runError} /> : null}
            <RunProgress steps={steps} durations={durations} />
          </section>
        </div>
      ) : null}
    </div>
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
  catalog: (form) => `From your catalog (${form.catalogBrand ?? ""})`,
  "not-in-catalog": (form) => `${form.brief.brand?.trim() || "This brand"} is not in your catalog: add competitors`,
  "catalog-unavailable": () => "Catalog unavailable: the run will use the catalog",
};

interface BriefFieldsProps {
  form: BriefForm;
  /** The shared categories; null until read, or when reading them failed. */
  categories: readonly string[] | null;
  disabled?: boolean;
  onBrand: (brand: string) => void;
  onCategory: (category: string | null) => void;
  onBrief: (patch: Partial<ParsedBrief>) => void;
  onCompetitors: (values: string[]) => void;
}

function BriefFields({
  form,
  categories,
  disabled = false,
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
  const stageId = useId();
  const { brief } = form;
  // Without the shared list, the brief's own category is the only option, so it still shows.
  const options = categories ?? (brief.category ? [brief.category] : []);
  const category = categories ? (sharedCategory(brief.category, categories) ?? "") : (brief.category ?? "");

  const toggleBand = (band: AgeBand) => {
    const on = brief.target_age_bands.includes(band);
    const bands = on ? brief.target_age_bands.filter((b) => b !== band) : [...brief.target_age_bands, band];
    onBrief({ target_age_bands: AGE_BANDS.filter((b) => bands.includes(b)) });
  };

  return (
    <section aria-label="Parsed brief" className="flex flex-col gap-6 rounded-2xl border border-border bg-card/60 p-6">
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <label htmlFor={brandId} className="text-sm font-medium">
            Brand
          </label>
          <input
            id={brandId}
            type="text"
            value={brief.brand ?? ""}
            disabled={disabled}
            onChange={(event) => onBrand(event.target.value)}
            className={INPUT}
          />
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
            value={brief.budget_eur ?? ""}
            placeholder="Not stated"
            disabled={disabled}
            onChange={(event) => {
              const value = event.target.valueAsNumber;
              onBrief({ budget_eur: Number.isFinite(value) ? value : null });
            }}
            className={INPUT}
          />
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor={categoryId} className="text-sm font-medium">
            Category
          </label>
          <select
            id={categoryId}
            value={category}
            required
            disabled={disabled}
            onChange={(event) => onCategory(event.target.value || null)}
            className={cn(INPUT, "bg-card", category === "" && "text-muted-foreground")}
          >
            <option value="">Pick a category</option>
            {options.map((name) => (
              <option key={name} value={name}>
                {categoryLabel(name)}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor={timelineId} className="text-sm font-medium">
            Timeline
          </label>
          <input
            id={timelineId}
            type="text"
            value={brief.timeline ?? ""}
            placeholder="Not stated"
            disabled={disabled}
            onChange={(event) => onBrief({ timeline: event.target.value === "" ? null : event.target.value })}
            className={INPUT}
          />
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor={wantedId} className="text-sm font-medium">
            Creators wanted
          </label>
          <input
            id={wantedId}
            type="number"
            min={1}
            max={MAX_CREATORS_WANTED}
            step={1}
            inputMode="numeric"
            value={brief.creators_wanted ?? ""}
            placeholder="Best fits"
            disabled={disabled}
            onChange={(event) => onBrief({ creators_wanted: creatorsWanted(event.target.value) })}
            className={INPUT}
          />
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor={stageId} className="text-sm font-medium">
            Stage
          </label>
          <select
            id={stageId}
            value={brief.objective_stage ?? ""}
            disabled={disabled}
            onChange={(event) => onBrief({ objective_stage: objectiveStage(event.target.value) })}
            className={cn(INPUT, "bg-card", !brief.objective_stage && "text-muted-foreground")}
          >
            {FUNNEL_STAGES.map((stage) => (
              <option key={stage} value={stage}>
                {STAGE_LABEL[stage]}
              </option>
            ))}
            <option value="">{STAGE_NOT_SET}</option>
          </select>
        </div>
      </div>

      <fieldset disabled={disabled} className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">Age bands</legend>
        <div className="flex flex-wrap gap-2">
          {AGE_BANDS.map((band) => {
            const on = brief.target_age_bands.includes(band);
            return (
              <button
                key={band}
                type="button"
                aria-pressed={on}
                onClick={() => toggleBand(band)}
                className={cn(
                  "min-h-11 min-w-16 rounded-full border px-4 text-sm font-medium tabular-nums transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50",
                  on
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-transparent text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                {band}
              </button>
            );
          })}
        </div>
      </fieldset>

      <ChipInput
        label="Countries"
        values={brief.target_countries}
        onChange={(values) => onBrief({ target_countries: values })}
        normalize={countryCode}
        invalidHint="Use a two-letter country code, like RO"
        placeholder="Add a country code, like RO"
        disabled={disabled}
      />

      <ChipInput
        label="Objectives"
        values={brief.objectives}
        onChange={(values) => onBrief({ objectives: values })}
        commaSeparates={false}
        placeholder="Add an objective"
        disabled={disabled}
      />

      <ChipInput
        label="Mandatory messages"
        values={brief.mandatory_messages}
        onChange={(values) => onBrief({ mandatory_messages: values })}
        commaSeparates={false}
        placeholder="Add a message the content must carry"
        disabled={disabled}
      />

      <ChipInput
        label="Exclusions"
        values={brief.exclusions}
        onChange={(values) => onBrief({ exclusions: values })}
        commaSeparates={false}
        placeholder="Add an exclusion"
        disabled={disabled}
      />

      <div className="flex flex-col gap-2">
        <ChipInput
          label="Competitors"
          values={form.competitors}
          onChange={onCompetitors}
          placeholder="Add a competitor"
          disabled={disabled}
        />
        <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
          <BookOpen aria-hidden className="size-3.5" />
          {form.competitorsEdited ? "Edited by you" : SOURCE_NOTE[form.competitorSource](form)}
        </p>
      </div>
    </section>
  );
}

const INPUT =
  "h-11 w-full rounded-lg border border-input bg-transparent px-3 text-sm placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50";
