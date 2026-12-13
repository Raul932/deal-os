"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

/** The longest wait between two refreshes. */
const MAX_DELAY_MS = 30_000;
/** After this long without the work finishing, the hook stops asking. */
const GIVE_UP_AFTER_MS = 5 * 60_000;

/** Calls `router.refresh()` while `active`: the server component reads its data again, for
 * example while the Vault's card pictures are being made. The wait starts at `intervalMs` and
 * doubles (4 s, 8 s, 16 s, then 30 s). It pauses while the tab is hidden, starting over from
 * `intervalMs` when the tab is shown again, and stops after five minutes of waiting; `gaveUp`
 * is then true so the page can say so. Stops when `active` turns false or on unmount. */
export function useRefreshWhile(active: boolean, intervalMs: number): { gaveUp: boolean } {
  const router = useRouter();
  const [gaveUp, setGaveUp] = useState(false);
  useEffect(() => {
    if (!active) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = intervalMs;
    let waited = 0;
    const stop = () => {
      clearTimeout(timer);
      timer = undefined;
    };
    const schedule = () => {
      stop();
      timer = setTimeout(() => {
        router.refresh();
        waited += delay;
        if (waited >= GIVE_UP_AFTER_MS) {
          setGaveUp(true);
          return;
        }
        delay = Math.min(delay * 2, MAX_DELAY_MS);
        schedule();
      }, delay);
    };
    const onVisibility = () => {
      stop();
      delay = intervalMs;
      waited = 0;
      if (document.visibilityState === "visible") {
        router.refresh();
        schedule();
      }
    };
    if (document.visibilityState !== "hidden") schedule();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
      setGaveUp(false);
    };
  }, [active, intervalMs, router]);
  return { gaveUp: active && gaveUp };
}
