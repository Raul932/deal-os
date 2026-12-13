"use client";

import { useEffect } from "react";

/**
 * Scrolls the element with this id into view and moves focus to it once, on mount: the
 * campaign card a wall item opened (#165), so keyboard and screen-reader users land on it.
 */
export function FocusCampaign({ targetId }: { targetId: string }) {
  useEffect(() => {
    const target = document.getElementById(targetId);
    if (!target) return;
    target.scrollIntoView({ block: "start" });
    target.focus({ preventScroll: true });
  }, [targetId]);
  return null;
}
