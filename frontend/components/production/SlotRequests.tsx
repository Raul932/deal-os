"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

type SlotRequests = {
  /** True while any slot request, or the refresh that follows it, is still running, or while locked. */
  busy: boolean;
  /** True while the analysis runs again (#116): no slot can be reviewed until it is done. */
  locked: boolean;
  setSlotBusy: (slotId: number, busy: boolean) => void;
};

const NONE: SlotRequests = { busy: false, locked: false, setSlotBusy: () => {} };
const SlotRequestsContext = createContext<SlotRequests>(NONE);

/**
 * Lets Publish to Vault know that a slot's approval is still being saved. `locked` holds every
 * slot action and Publish while the analysis re-runs.
 */
export function SlotRequestsProvider({ children, locked = false }: { children: ReactNode; locked?: boolean }) {
  const [busyIds, setBusyIds] = useState<ReadonlySet<number>>(new Set());
  const setSlotBusy = useCallback((slotId: number, busy: boolean) => {
    setBusyIds((current) => {
      if (current.has(slotId) === busy) return current;
      const next = new Set(current);
      if (busy) next.add(slotId);
      else next.delete(slotId);
      return next;
    });
  }, []);
  const value = useMemo(
    () => ({ busy: busyIds.size > 0 || locked, locked, setSlotBusy }),
    [busyIds, locked, setSlotBusy],
  );
  return <SlotRequestsContext value={value}>{children}</SlotRequestsContext>;
}

export const useSlotRequests = () => useContext(SlotRequestsContext);

/** Reports one slot's in-flight state to the provider, and clears it on unmount. */
export function useReportSlotBusy(slotId: number, busy: boolean) {
  const { setSlotBusy } = useSlotRequests();
  useEffect(() => {
    setSlotBusy(slotId, busy);
    return () => setSlotBusy(slotId, false);
  }, [slotId, busy, setSlotBusy]);
}
