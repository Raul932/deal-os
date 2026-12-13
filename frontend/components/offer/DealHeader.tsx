"use client";

import { ChevronLeft, Radar } from "lucide-react";
import Link from "next/link";
import { useId, type ReactNode } from "react";

import { categoryLabel } from "@/lib/creator-pricing";
import { STATUSES, STATUS_LABEL, formatBuilt, type OfferStatus } from "@/lib/deals";
import type { Offer } from "@/lib/offer-state";
import { contactedLine, type BrandOutreach } from "@/lib/radar";
import { useNow } from "@/lib/use-now";

const FROM: Record<Offer["source"], string> = {
  brief: "From a brief",
  radar: "From the Radar",
  production: "From a production",
};

export interface DealHeaderProps {
  offer: Offer;
  status: OfferStatus;
  onStatus(status: OfferStatus): void;
  /** Disables the status select while a change is saving. */
  statusBusy?: boolean;
  actions?: ReactNode;
  /** The brand's newest outreach (#160), shown as "Contacted 2 days ago · Email". */
  contacted?: BrandOutreach | null;
}

/** The deal page's header: brand, category and id, the status, where it came from, and actions. */
export function DealHeader({ offer, status, onStatus, statusBusy = false, actions, contacted }: DealHeaderProps) {
  const now = useNow();
  const statusId = useId();
  return (
    <header className="flex flex-col gap-2">
      <Link
        href="/deal-room"
        className="inline-flex min-h-11 w-fit items-center gap-1 rounded-lg pr-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <ChevronLeft aria-hidden className="size-4" />
        Deal Room
      </Link>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">
          {offer.brand}{" "}
          <span className="font-normal text-muted-foreground">
            · {categoryLabel(offer.category)} · Offer #{offer.id}
          </span>
        </h1>
        {offer.source === "radar" && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium">
            <Radar aria-hidden className="size-3.5" />
            Radar
          </span>
        )}
        <div className="flex items-center gap-2">
          <label htmlFor={statusId} className="sr-only">
            Status
          </label>
          <select
            id={statusId}
            value={status}
            disabled={statusBusy}
            onChange={(event) => onStatus(event.target.value as OfferStatus)}
            className="h-9 rounded-lg border border-input bg-card px-2.5 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {actions ? <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      <p className="text-sm text-muted-foreground">
        {FROM[offer.source]}
        {now ? ` · built ${formatBuilt(offer.created_at, now)}` : null}
        {now && contacted ? ` · ${contactedLine(contacted, now)}` : null}
      </p>
    </header>
  );
}
