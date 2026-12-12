"use client";

import { useSyncExternalStore } from "react";

// A built time ("Today 18:44") depends on the browser's clock and time zone: the server
// renders none, and the browser fills it in after hydration, so the two never disagree.
let firstSeen: number | null = null;
const noSubscribe = () => () => {};
const browserNow = () => (firstSeen ??= Date.now());
const serverNow = () => null;

/** The time the page was first shown in the browser; null on the server and while hydrating. */
export function useNow(): Date | null {
  const now = useSyncExternalStore(noSubscribe, browserNow, serverNow);
  return now === null ? null : new Date(now);
}
