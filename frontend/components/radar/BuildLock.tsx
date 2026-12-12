"use client";

import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

interface BuildLock {
  /** True while any card in the feed is building. */
  busy: boolean;
  /** Takes the lock; false if a build already holds it. */
  acquire: () => boolean;
  release: () => void;
}

// Without a provider (a card rendered alone) there is nothing to share: never busy.
const NO_LOCK: BuildLock = { busy: false, acquire: () => true, release: () => {} };
const BuildLockContext = createContext<BuildLock>(NO_LOCK);

/** One counter-campaign build at a time across the feed, so none is saved unseen. */
export function BuildLockProvider({ children }: { children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  // A ref too: two clicks in one tick must not both get the lock before the re-render.
  const heldRef = useRef(false);
  const acquire = useCallback(() => {
    if (heldRef.current) return false;
    heldRef.current = true;
    setBusy(true);
    return true;
  }, []);
  const release = useCallback(() => {
    heldRef.current = false;
    setBusy(false);
  }, []);
  const value = useMemo(() => ({ busy, acquire, release }), [busy, acquire, release]);
  return <BuildLockContext.Provider value={value}>{children}</BuildLockContext.Provider>;
}

export const useBuildLock = () => useContext(BuildLockContext);
