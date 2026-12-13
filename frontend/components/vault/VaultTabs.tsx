"use client";

import { useRef, type KeyboardEvent } from "react";

import { cn } from "@/lib/utils";
import { VAULT_TABS, type VaultTab } from "@/lib/vault";

/** The id of a tab's button, for the panel's `aria-labelledby`. */
export const tabId = (base: string, tab: VaultTab) => `${base}-tab-${tab}`;

/**
 * All, Placements, Events and Catalog tracks, each with its count. Arrow keys, Home and End move
 * between the tabs and choose the one they land on.
 */
export function VaultTabs({
  tab,
  counts,
  onTab,
  idBase,
  panelId,
}: {
  tab: VaultTab;
  counts: Record<VaultTab, number>;
  onTab(t: VaultTab): void;
  idBase: string;
  panelId: string;
}) {
  const list = useRef<HTMLDivElement>(null);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const at = VAULT_TABS.findIndex((t) => t.key === tab);
    const last = VAULT_TABS.length - 1;
    const next =
      event.key === "ArrowRight"
        ? (at + 1) % VAULT_TABS.length
        : event.key === "ArrowLeft"
          ? (at + last) % VAULT_TABS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? last
              : null;
    if (next === null) return;
    event.preventDefault();
    const key = VAULT_TABS[next]!.key;
    onTab(key);
    list.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
  }

  return (
    <div
      ref={list}
      role="tablist"
      aria-label="Kind of inventory"
      onKeyDown={onKeyDown}
      className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border"
    >
      {VAULT_TABS.map(({ key, label }) => {
        const selected = key === tab;
        return (
          <button
            key={key}
            id={tabId(idBase, key)}
            type="button"
            role="tab"
            aria-selected={selected}
            aria-controls={panelId}
            tabIndex={selected ? 0 : -1}
            onClick={() => onTab(key)}
            className={cn(
              "-mb-px inline-flex min-h-10 shrink-0 items-center gap-2 border-b-2 px-3 text-sm font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
              selected
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {label}
            <span
              className={cn(
                "rounded-full px-1.5 text-xs tabular-nums",
                selected ? "bg-primary/15 text-primary" : "bg-muted text-muted-foreground",
              )}
            >
              {counts[key]}
            </span>
          </button>
        );
      })}
    </div>
  );
}
