"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Loader2, RotateCcw, ScanSearch } from "lucide-react";

import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { UrlAnalysisResult } from "@/components/UrlAnalysisResult";
import {
  analyzeErrorMessage,
  analyzeUrl,
  checkUrl,
  incompleteNotes,
  isLinkError,
  type UrlAnalysis,
} from "@/lib/analyze-url";
import { upsertStep, type RunEvent } from "@/lib/sse";

type Phase = "idle" | "running" | "done" | "error";

/**
 * The Live URL Analyzer: paste a post link, watch the run, see the brands in it.
 * Closing the drawer aborts a run and clears the state. The top bar remounts this component
 * (new `key`) when the organization or the page changes, which does the same.
 */
export function UrlAnalyzerDrawer({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [text, setText] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [steps, setSteps] = useState<RunEvent[]>([]);
  const [result, setResult] = useState<UrlAnalysis | null>(null);
  const [elapsedSec, setElapsedSec] = useState<number | null>(null);
  // The link itself is wrong (client check or the backend's 422); `runError` is anything else.
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const error = fieldError ?? runError;

  const controllerRef = useRef<AbortController | null>(null);
  // Bumped by every new run and on unmount: events of an older run are dropped.
  const runIdRef = useRef(0);
  // The run id of the result on screen: a sponsor save that finishes after the drawer was
  // closed (or another run started) must not start a run nobody asked for.
  const shownRunIdRef = useRef(0);
  // The result or the progress sits in this one element, so keyboard focus can stay on it
  // while a button inside is replaced.
  const panelRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(
    () => () => {
      runIdRef.current += 1;
      controllerRef.current?.abort();
    },
    [],
  );

  const running = phase === "running";

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (running) return;
    const checked = checkUrl(text);
    if (!checked.ok) {
      setFieldError(checked.message);
      setRunError(null);
      setPhase("error");
      setSteps([]);
      return;
    }
    await run(checked.url);
  }

  /** One analyzer run of `url`; also used to run the same link again after a sponsor is added. */
  async function run(url: string) {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const runId = ++runIdRef.current;
    const current = () => runIdRef.current === runId;

    setPhase("running");
    setFieldError(null);
    setRunError(null);
    setSteps([]);
    setResult(null);
    setElapsedSec(null);
    const started = performance.now();

    try {
      const analysis = await analyzeUrl(url, {
        signal: controller.signal,
        onEvent: (e) => {
          if (current()) setSteps((s) => upsertStep(s, e));
        },
      });
      if (!current()) return;
      shownRunIdRef.current = runId;
      setResult(analysis);
      setElapsedSec(Math.round((performance.now() - started) / 1000));
      setPhase("done");
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      if (isLinkError(err)) setFieldError(analyzeErrorMessage(err));
      else setRunError(analyzeErrorMessage(err));
      setPhase("error");
    }
  }

  /** A brand was saved as a roster sponsor: run the same link again, if its result is still shown. */
  function onSponsorAdded(url: string) {
    if (shownRunIdRef.current !== runIdRef.current) return;
    panelRef.current?.focus();
    void run(url);
  }

  function clear() {
    runIdRef.current += 1;
    controllerRef.current?.abort();
    controllerRef.current = null;
    setText("");
    setPhase("idle");
    setSteps([]);
    setResult(null);
    setElapsedSec(null);
    setFieldError(null);
    setRunError(null);
  }

  function reset() {
    clear();
    inputRef.current?.focus();
  }

  function handleOpenChange(next: boolean) {
    if (!next) clear();
    onOpenChange(next);
  }

  return (
    <Sheet open={open} onOpenChange={handleOpenChange}>
      <SheetContent side="right" className="gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-xl">
        <SheetHeader className="gap-1 p-6 pr-14">
          <SheetTitle className="text-lg font-semibold">Live URL Analyzer</SheetTitle>
          <SheetDescription>Paste a YouTube or TikTok link to see which brands appear in it.</SheetDescription>
        </SheetHeader>

        <div className="flex flex-col gap-5 px-6 pb-6">
          {phase !== "done" && (
            <form onSubmit={onSubmit} className="flex flex-col gap-2" noValidate>
              <label htmlFor="url-analyzer-link" className="text-sm font-medium">
                Video link
              </label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  ref={inputRef}
                  id="url-analyzer-link"
                  type="url"
                  inputMode="url"
                  autoComplete="off"
                  autoFocus
                  placeholder="https://www.youtube.com/watch?v=…"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  disabled={running}
                  aria-invalid={fieldError ? true : undefined}
                  aria-describedby={error ? "url-analyzer-error" : undefined}
                  className="min-h-11 min-w-0 flex-1 rounded-lg border border-input bg-transparent px-3 text-sm outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60"
                />
                <Button type="submit" className="min-h-11 px-4" disabled={running}>
                  {running ? (
                    <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
                  ) : (
                    <ScanSearch aria-hidden />
                  )}
                  {running ? "Analyzing…" : "Analyze"}
                </Button>
              </div>
            </form>
          )}

          {error && (
            <p id="url-analyzer-error" role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}

          <div
            ref={panelRef}
            tabIndex={-1}
            role="region"
            aria-label="Analysis"
            className="flex flex-col gap-5 outline-none"
          >
          {phase === "done" && result ? (
            <>
              <UrlAnalysisResult
                analysis={result}
                elapsedSec={elapsedSec}
                notes={incompleteNotes(steps)}
                onSponsorAdded={() => onSponsorAdded(result.url)}
              />
              <Button variant="outline" className="min-h-11 w-fit px-4" onClick={reset}>
                <RotateCcw aria-hidden />
                Analyze another link
              </Button>
            </>
          ) : (
            <RunProgress steps={steps} />
          )}
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
