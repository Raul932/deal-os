import { Plus } from "lucide-react";

import { CreatorAvatar } from "@/components/CreatorAvatar";
import { formatViews } from "@/lib/creators";
import type { FunnelStage } from "@/lib/funnel";
import { benchReasonLabel, type OfferCreator } from "@/lib/offer-state";
import { formatEur } from "@/lib/pricing";
import { cn } from "@/lib/utils";
import { RoleChip } from "./RoleChip";

export interface BenchRowProps {
  creator: OfferCreator;
  priceCents: number;
  /** What adding leaves of the budget, in cents (negative: over); null without a budget. */
  effectCents: number | null;
  /** The CPM `priceCents` works out to over the median views (#131); null without views. */
  cpmCents?: number | null;
  /** The CPM is at the configured multiple of the offer CPM or more: "High price for the reach". */
  highCpm?: boolean;
  onAdd(): void;
  /** A Won deal (#131): Add is disabled. */
  disabled?: boolean;
  /**
   * The creator's funnel role (#131), shown as a plain chip: a Bench creator is not in the offer,
   * so it is not counted as a line that serves the brief.
   */
  role?: FunnelStage | null;
}

/** A creator who fits the brief but is not in the offer: one line, why the run left them out, and Add. */
export function BenchRow({
  creator,
  priceCents,
  effectCents,
  cpmCents = null,
  highCpm = false,
  onAdd,
  disabled = false,
  role = null,
}: BenchRowProps) {
  const over = effectCents !== null && effectCents < 0;
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <CreatorAvatar name={creator.name} src={creator.avatar_url ?? null} size="sm" />
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{creator.name}</p>
        <p className="truncate text-xs text-muted-foreground">
          {Math.round(creator.match_score * 100)} match · {formatViews(creator.median_views_10)} median views
          {cpmCents !== null && ` · ${formatEur(cpmCents)} CPM at this price`}
        </p>
        {highCpm && cpmCents !== null && (
          <p className="truncate text-xs font-medium text-severity-soft">High price for the reach</p>
        )}
        {/* Why the run left them out; a creator the rep took out of the offer has no such reason. */}
        {!creator.included && <p className="truncate text-xs text-muted-foreground">{benchReasonLabel(creator)}</p>}
        <RoleChip role={role} className="mt-1" />
      </div>
      <div className="flex flex-col items-end text-right">
        <span className="font-medium tabular-nums">{formatEur(priceCents)}</span>
        {effectCents !== null && (
          <span className={cn("text-xs tabular-nums", over ? "text-severity-hard" : "text-severity-clean")}>
            {over ? `${formatEur(-effectCents)} over budget` : `${formatEur(effectCents)} left`}
          </span>
        )}
      </div>
      <button
        type="button"
        onClick={onAdd}
        disabled={disabled}
        aria-label={`Add ${creator.name} to the offer`}
        className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-border px-3 text-sm font-medium outline-none transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
      >
        <Plus aria-hidden className="size-4" />
        Add
      </button>
    </li>
  );
}
