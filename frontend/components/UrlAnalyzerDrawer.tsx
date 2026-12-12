"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Loader2, RotateCcw, ScanSearch } from "lucide-react";

import { MockDataBanner } from "@/components/MockDataBanner";
import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { UrlAnalysisResult } from "@/components/UrlAnalysisResult";
import { analyzeErrorMessage, analyzeUrl, checkUrl, type UrlAnalysis } from "@/lib/analyze-url";
import { upsertStep, type RunEvent } from "@/lib/sse";

type Phase = "idle" | "running" | "done" | "error";

/**
 * The Live URL Analyzer: paste a post link, watch the run, see the brands in it.
 * The state lives here, outside `SheetContent`, so closing the drawer keeps the run and
 * its result; the top bar keeps this component mounted on every workspace.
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
  const [error, setError] = useState<string | null>(null);

  const controllerRef = useRef<AbortController | null>(null);
  // Bumped by every new run and on unmount: events of an older run are dropped.
  const runIdRef = useRef(0);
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
      setError(checked.message);
      setPhase("error");
      setSteps([]);
      return;
    }

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    const runId = ++runIdRef.current;
    const current = () => runIdRef.current === runId;

    setPhase("running");
    setError(null);
    setSteps([]);
    setResult(null);
    setElapsedSec(null);
    const started = performance.now();

    try {
      const analysis = await analyzeUrl(checked.url, {
        signal: controller.signal,
        onEvent: (e) => {
          if (current()) setSteps((s) => upsertStep(s, e));
        },
      });
      if (!current()) return;
      setResult(analysis);
      setElapsedSec(Math.round((performance.now() - started) / 1000));
      setPhase("done");
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      setError(analyzeErrorMessage(err));
      setPhase("error");
    }
  }

  function reset() {
    setText("");
    setPhase("idle");
    setSteps([]);
    setResult(null);
    setElapsedSec(null);
    setError(null);
    inputRef.current?.focus();
  }

  return (
    <Sheet open={open} onOpenChange={(next) => onOpenChange(next)}>
      <SheetContent side="right" className="gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-xl">
        <SheetHeader className="gap-1 p-6 pr-14">
          <SheetTitle className="text-lg font-semibold">Live URL Analyzer</SheetTitle>
          <SheetDescription>Paste a YouTube or TikTok link to see which brands appear in it.</SheetDescription>
        </SheetHeader>

        <div className="flex flex-col gap-5 px-6 pb-6">
          <MockDataBanner />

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
                  aria-invalid={phase === "error" || undefined}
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

          {phase === "done" && result ? (
            <>
              <UrlAnalysisResult analysis={result} elapsedSec={elapsedSec} />
              <Button variant="outline" className="min-h-11 w-fit px-4" onClick={reset}>
                <RotateCcw aria-hidden />
                Analyze another link
              </Button>
            </>
          ) : (
            <RunProgress steps={steps} />
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
