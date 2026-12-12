"use client";

import { useRef, type KeyboardEvent } from "react";
import { cn } from "cn";
import type { Tier } from "@/lib/offer-state";

const TIERS: Tier[] = [1, 2];

/** A two-option segmented control (radio group): arrow keys move and select, like native radios. */
export function TierSwitch({ value, onChange }: { value: Tier; onChange(tier: Tier): void }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const index = (TIERS.indexOf(value) + step + TIERS.length) % TIERS.length;
    const next = TIERS[index] ?? value;
    onChange(next);
    refs.current[index]?.focus();
  }

  return (
    <div
      role="radiogroup"
      aria-label="Offer tier"
      onKeyDown={onKeyDown}
      className="inline-flex w-fit rounded-lg bg-muted p-1"
    >
      {TIERS.map((tier, i) => {
        const checked = tier === value;
        return (
          <button
            key={tier}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            tabIndex={checked ? 0 : -1}
            onClick={() => onChange(tier)}
            className={cn(
              "min-h-11 rounded-md px-5 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
              checked ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
            )}
          >
            Tier {tier}
          </button>
        );
      })}
    </div>
  );
}
