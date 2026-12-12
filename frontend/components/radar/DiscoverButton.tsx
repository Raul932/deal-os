"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import { discoverySummary } from "@/lib/prospects";

/** Searches TikTok and YouTube for new Romanian creators, then reloads the prospects. */
export function DiscoverButton() {
  const router = useRouter();
  // A ref, not state: a double click must not start a second run before the re-render.
  const runningRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const [running, setRunning] = useState(false);
  const [summary, setSummary] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Leaving the page stops the run and drops its stale result.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      abortRef.current = null;
      runningRef.current = false;
    },
    [],
  );

  async function discover() {
    if (runningRef.current) return;
    runningRef.current = true;
    setRunning(true);
    setSummary(null);
    setNotes([]);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const result = await unwrap(
        api.POST("/api/radar/future-stars/discover", { signal: controller.signal }),
      );
      if (controller.signal.aborted) return;
      setSummary(discoverySummary(result));
      setNotes(result.notes);
      router.refresh();
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(briefErrorMessage(e));
    } finally {
      if (!controller.signal.aborted) {
        runningRef.current = false;
        setRunning(false);
      }
    }
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <Button type="button" className="min-h-11 gap-2 px-4" disabled={running} onClick={discover}>
        <Search aria-hidden className={running ? "animate-pulse motion-reduce:animate-none" : undefined} />
        {running ? "Searching…" : "Discover"}
      </Button>
      <p aria-live="polite" className="text-sm text-muted-foreground tabular-nums">
        {summary}
      </p>
      {notes.length > 0 && (
        <ul aria-label="Skipped during discovery" className="max-w-sm text-right text-sm text-muted-foreground">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {error && (
        <p role="alert" className="max-w-xs text-right text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
