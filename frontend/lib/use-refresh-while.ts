"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Calls `router.refresh()` every `intervalMs` while `active`: the server component reads its
 * data again, for example while the Vault's card pictures are being made. Stops when `active`
 * turns false or the component unmounts. */
export function useRefreshWhile(active: boolean, intervalMs: number): void {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => router.refresh(), intervalMs);
    return () => clearInterval(timer);
  }, [active, intervalMs, router]);
}
