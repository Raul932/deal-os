"use client";

import { ClipboardList, Download } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";

type Action = "queue" | "import";

/**
 * The Chrome profile check: how many prospects are checked, "Prepare next 10" writes the queue
 * file the Chrome session reads, and "Load check results" imports the files it wrote.
 */
export function ProfileCheckStrip({ checked, total }: { checked: number; total: number }) {
  const router = useRouter();
  // A ref, not state: a double click must not send a second request before the re-render.
  const busyRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Leaving the page stops the fetch, drops its stale result and unlocks the buttons.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      abortRef.current = null;
      busyRef.current = false;
      setBusy(null);
      setSummary(null);
      setWarnings([]);
      setError(null);
    },
    [],
  );

  async function run(action: Action) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(action);
    setSummary(null);
    setWarnings([]);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      if (action === "queue") {
        const queue = await unwrap(
          api.POST("/api/radar/future-stars/checks/queue", { signal: controller.signal }),
        );
        if (controller.signal.aborted) return;
        const n = queue.prospects.length;
        setSummary(
          n === 0 ? "No unchecked prospects left" : `${n} ${n === 1 ? "prospect" : "prospects"} written to the queue`,
        );
      } else {
        const result = await unwrap(
          api.POST("/api/radar/future-stars/checks/import", { signal: controller.signal }),
        );
        if (controller.signal.aborted) return;
        setSummary(`${result.loaded} loaded, ${result.skipped} skipped`);
        setWarnings(result.warnings);
      }
      router.refresh();
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(briefErrorMessage(e));
    } finally {
      if (!controller.signal.aborted) {
        busyRef.current = false;
        setBusy(null);
      }
    }
  }

  return (
    <section
      aria-label="Profile check"
      className="flex flex-col gap-3 rounded-lg border border-border p-4 sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex min-w-0 flex-col">
        <p className="font-medium tabular-nums">{`Profile check: ${checked} of ${total} checked`}</p>
        {/* Always mounted, so screen readers announce the result; no space while it is empty. */}
        <p aria-live="polite" className="text-sm text-muted-foreground tabular-nums not-empty:mt-1">
          {busy === "queue" ? "Writing the queue…" : busy === "import" ? "Loading the check results…" : summary}
        </p>
        {warnings.length > 0 && (
          <ul aria-label="Skipped check files" className="mt-1 list-disc pl-5 text-sm text-muted-foreground">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        {error && (
          <p role="alert" className="mt-1 text-sm text-destructive">
            {error}
          </p>
        )}
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          className="min-h-11 gap-2 px-4"
          disabled={busy !== null}
          onClick={() => run("queue")}
        >
          <ClipboardList aria-hidden />
          Prepare next 10
        </Button>
        <Button
          type="button"
          variant="outline"
          className="min-h-11 gap-2 px-4"
          disabled={busy !== null}
          onClick={() => run("import")}
        >
          <Download aria-hidden />
          Load check results
        </Button>
      </div>
    </section>
  );
}
