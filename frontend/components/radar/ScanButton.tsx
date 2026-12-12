"use client";

import { RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import { scanSummary } from "@/lib/radar";

/** Re-clusters the org's paid exposures into campaigns, then reloads the feed. */
export function ScanButton() {
  const router = useRouter();
  // A ref, not state: a double click must not start a second scan before the re-render.
  const scanningRef = useRef(false);
  const [scanning, setScanning] = useState(false);
  const [summary, setSummary] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  // Leaving the page (or hiding it in Activity) stops the scan and drops its stale result.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      abortRef.current = null;
      scanningRef.current = false;
      setScanning(false);
      setSummary(null);
      setError(null);
    },
    [],
  );

  async function scan() {
    if (scanningRef.current) return;
    scanningRef.current = true;
    setScanning(true);
    setSummary(null);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const counts = await unwrap(api.POST("/api/radar/scan", { signal: controller.signal }));
      if (controller.signal.aborted) return;
      setSummary(scanSummary(counts));
      router.refresh();
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(briefErrorMessage(e));
    } finally {
      if (!controller.signal.aborted) {
        scanningRef.current = false;
        setScanning(false);
      }
    }
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <Button type="button" className="min-h-11 gap-2 px-4" disabled={scanning} onClick={scan}>
        <RefreshCw aria-hidden className={scanning ? "animate-spin motion-reduce:animate-none" : undefined} />
        {scanning ? "Scanning…" : "Scan now"}
      </Button>
      <p aria-live="polite" className="text-sm text-muted-foreground tabular-nums">
        {summary}
      </p>
      {error && (
        <p role="alert" className="max-w-xs text-right text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
