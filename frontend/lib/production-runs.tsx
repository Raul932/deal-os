"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { api, unwrap } from "./api";
import { finished, type ProductionSummary } from "./script-runs";
import { MAX_BACKOFF_MS, POLL_INTERVAL_MS } from "./use-creator-polling";

export interface ProductionRuns {
  /** The organization's scripts, newest first, as the last answer of `GET /api/productions`. */
  productions: ProductionSummary[];
  /** True once a list has arrived. */
  loaded: boolean;
  /** True while any script is analyzing. */
  analyzing: boolean;
  /** Runs this page saw finish, oldest first, until opened or dismissed. */
  notices: ProductionSummary[];
  dismiss(id: number): void;
  /** Reads the list again now: call it after a request that starts or ends a run. */
  refresh(): Promise<void>;
}

const IDLE: ProductionRuns = {
  productions: [],
  loaded: false,
  analyzing: false,
  notices: [],
  dismiss: () => {},
  refresh: async () => {},
};

const Context = createContext<ProductionRuns>(IDLE);

/** The script runs of the organization, known on every page of the console. */
export function useProductionRuns(): ProductionRuns {
  return useContext(Context);
}

/**
 * Reads `GET /api/productions` on mount, on `refresh()` and when the tab is visible again. While
 * any script analyzes it polls every 2 s, as creator indexing does: the next poll only after the
 * last one settled, paused while the tab is hidden, the wait doubling up to 30 s after a failure.
 * A run seen analyzing that turns ready or failed becomes a notice. A failed read keeps the last
 * list. Never reads the pathname (runtime data on dynamic routes: it would suspend the layout).
 */
export function ProductionRunsProvider({ children }: { children: ReactNode }) {
  const [productions, setProductions] = useState<ProductionSummary[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [notices, setNotices] = useState<ProductionSummary[]>([]);
  const previous = useRef<ProductionSummary[] | null>(null);
  // Answers can arrive out of order (a poll and a refresh): only the newest request is kept.
  const sent = useRef(0);
  const accepted = useRef(0);

  const load = useCallback(async () => {
    const ticket = ++sent.current;
    const fresh = await unwrap(api.GET("/api/productions"));
    if (ticket < accepted.current) return fresh;
    accepted.current = ticket;
    const before = previous.current;
    previous.current = fresh;
    setProductions(fresh);
    setLoaded(true);
    if (before) {
      const done = finished(before, fresh);
      if (done.length > 0) {
        const ids = new Set(done.map((p) => p.id));
        setNotices((current) => [...current.filter((n) => !ids.has(n.id)), ...done]);
      }
    }
    return fresh;
  }, []);

  const refresh = useCallback(async () => {
    try {
      await load();
    } catch {
      // Keep the last list: the next poll or refresh tries again.
    }
  }, [load]);

  const dismiss = useCallback((id: number) => {
    setNotices((current) => current.filter((n) => n.id !== id));
  }, []);

  const analyzing = productions.some((p) => p.status === "analyzing");
  const analyzingRef = useRef(analyzing);
  useEffect(() => {
    analyzingRef.current = analyzing;
  });

  // First read, and a fresh read whenever the tab comes back while nothing polls.
  useEffect(() => {
    void refresh();
    const onVisibility = () => {
      if (document.visibilityState === "visible" && !analyzingRef.current) void refresh();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [refresh]);

  useEffect(() => {
    if (!analyzing) return;
    let stopped = false;
    let paused = false;
    let failed = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const hidden = () => document.visibilityState === "hidden";
    const schedule = (delay: number) => {
      timer = setTimeout(() => void poll(), delay);
    };
    async function poll() {
      if (hidden()) {
        paused = true;
        return;
      }
      try {
        const fresh = await load();
        if (stopped) return;
        failed = 0;
        // Still analyzing: keep going. Done: the effect re-runs with `analyzing` false and stops.
        if (fresh.some((p) => p.status === "analyzing")) schedule(POLL_INTERVAL_MS);
      } catch {
        if (stopped) return;
        failed += 1;
        schedule(Math.min(POLL_INTERVAL_MS * 2 ** failed, MAX_BACKOFF_MS));
      }
    }
    const onVisibility = () => {
      if (stopped || hidden() || !paused) return;
      paused = false;
      schedule(0);
    };
    document.addEventListener("visibilitychange", onVisibility);
    schedule(POLL_INTERVAL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [analyzing, load]);

  const value = useMemo(
    () => ({ productions, loaded, analyzing, notices, dismiss, refresh }),
    [productions, loaded, analyzing, notices, dismiss, refresh],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
