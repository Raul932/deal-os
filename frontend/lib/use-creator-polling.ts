"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api, unwrap } from "./api";
import { activeCount, type CreatorSummary } from "./setup";

export const POLL_INTERVAL_MS = 2000;
/** Failed polls in a row before the list says it can't check. */
export const FAILURES_BEFORE_NOTICE = 3;
/** Longest wait between polls while the backend keeps failing. */
export const MAX_BACKOFF_MS = 30_000;
/** Polling gives up after this long without any status change (hidden time does not count). */
export const STALL_AFTER_MS = 5 * 60_000;

/**
 * While any creator is pending or indexing, re-reads `GET /api/creators` every 2 s and hands
 * the rows to `setRows`. The next poll is scheduled only after the current one settles, so
 * requests never overlap. Calls `onSettled` once when a poll finds nothing active any more.
 *
 * - Call `markLocalChange()` whenever the rows are changed by hand (retry, add): a poll that
 *   was already in flight is then dropped instead of overwriting the newer rows.
 * - Polls pause while the tab is hidden and resume at once when it is visible again.
 * - After a failed poll the wait doubles, up to 30 s.
 * - After 5 minutes without a status change polling stops and `stalled` is true; `resume()`
 *   starts it again.
 */
export function useCreatorPolling(
  rows: CreatorSummary[],
  setRows: (rows: CreatorSummary[]) => void,
  opts: { intervalMs?: number; onSettled?: () => void } = {},
): { unreachable: boolean; stalled: boolean; resume: () => void; markLocalChange: () => void } {
  const { intervalMs = POLL_INTERVAL_MS } = opts;
  const [failures, setFailures] = useState(0);
  const [stalled, setStalled] = useState(false);
  const [runKey, setRunKey] = useState(0);
  const active = activeCount(rows) > 0;
  const latest = useRef({ setRows, onSettled: opts.onSettled });
  useEffect(() => {
    latest.current = { setRows, onSettled: opts.onSettled };
  });
  const generation = useRef(0);
  const markLocalChange = useCallback(() => {
    generation.current += 1;
  }, []);
  const resume = useCallback(() => {
    setStalled(false);
    setRunKey((k) => k + 1);
  }, []);

  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let paused = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failed = 0;
    let signature: string | null = null;
    let progressAt = Date.now();
    const hidden = () => document.visibilityState === "hidden";
    const schedule = (delay: number) => {
      timer = setTimeout(() => void poll(), delay);
    };
    // Keep going, unless nothing has changed for too long.
    const next = () => {
      if (Date.now() - progressAt >= STALL_AFTER_MS) setStalled(true);
      else schedule(Math.min(intervalMs * 2 ** failed, MAX_BACKOFF_MS));
    };
    async function poll() {
      if (hidden()) {
        paused = true;
        return;
      }
      const startedAt = generation.current;
      try {
        const fresh = await unwrap(api.GET("/api/creators"));
        if (stopped) return;
        failed = 0;
        setFailures(0);
        // Rows were changed by hand while this request was in flight: its answer is stale.
        if (generation.current !== startedAt) return next();
        const sig = fresh.map((r) => `${r.id}:${r.index_status}`).join();
        if (sig !== signature) {
          signature = sig;
          progressAt = Date.now();
        }
        latest.current.setRows(fresh);
        // Still active: keep going. Settled: the effect re-runs and stops.
        if (activeCount(fresh) > 0) next();
        else latest.current.onSettled?.();
      } catch {
        if (stopped) return;
        failed += 1;
        setFailures((n) => n + 1);
        next();
      }
    }
    const onVisibility = () => {
      if (stopped || hidden() || !paused) return;
      paused = false;
      progressAt = Date.now();
      schedule(0);
    };
    document.addEventListener("visibilitychange", onVisibility);
    schedule(intervalMs);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [active, intervalMs, runKey]);

  return {
    unreachable: active && failures >= FAILURES_BEFORE_NOTICE,
    stalled: active && stalled,
    resume,
    markLocalChange,
  };
}
