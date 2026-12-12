"use client";

import { useEffect, useRef, useState } from "react";

import { api, unwrap } from "./api";
import { activeCount, type CreatorSummary } from "./setup";

export const POLL_INTERVAL_MS = 2000;
/** Failed polls in a row before the list says it can't check. */
export const FAILURES_BEFORE_NOTICE = 3;

/**
 * While any creator is pending or indexing, re-reads `GET /api/creators` every 2 s and hands
 * the rows to `setRows`. The next poll is scheduled only after the current one settles, so
 * requests never overlap. Calls `onSettled` once when a poll finds nothing active any more.
 */
export function useCreatorPolling(
  rows: CreatorSummary[],
  setRows: (rows: CreatorSummary[]) => void,
  opts: { intervalMs?: number; onSettled?: () => void } = {},
): { unreachable: boolean } {
  const { intervalMs = POLL_INTERVAL_MS } = opts;
  const [failures, setFailures] = useState(0);
  const active = activeCount(rows) > 0;
  const latest = useRef({ setRows, onSettled: opts.onSettled });
  useEffect(() => {
    latest.current = { setRows, onSettled: opts.onSettled };
  });

  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const schedule = () => {
      timer = setTimeout(() => void poll(), intervalMs);
    };
    async function poll() {
      try {
        const next = await unwrap(api.GET("/api/creators"));
        if (stopped) return;
        setFailures(0);
        latest.current.setRows(next);
        // Still active: this effect keeps going. Settled: the effect re-runs and stops.
        if (activeCount(next) > 0) schedule();
        else latest.current.onSettled?.();
      } catch {
        if (stopped) return;
        setFailures((n) => n + 1);
        schedule();
      }
    }
    schedule();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [active, intervalMs]);

  return { unreachable: active && failures >= FAILURES_BEFORE_NOTICE };
}
