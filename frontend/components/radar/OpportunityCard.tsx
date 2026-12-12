import { CircleDot, CircleOff, TriangleAlert } from "lucide-react";
import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import {
  BUDGET_TIER_LABEL,
  formatScore,
  partnerWarning,
  RADAR_BUILD_LIVE,
  type Opportunity,
} from "@/lib/radar";
import { BuildButton } from "./BuildButton";

/** A competitor to pitch while the rival's campaign runs. */
export function OpportunityCard({ opportunity: o }: { opportunity: Opportunity }) {
  const Status = o.is_active ? CircleDot : CircleOff;
  const warning = partnerWarning(o);
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-border bg-background p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">{o.brand}</h3>
        <span className="text-sm font-semibold tabular-nums">{`Score ${formatScore(o.score)}`}</span>
      </div>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <Status aria-hidden className="size-4" />
          {o.is_active ? "Active now" : "Not advertising now"}
        </span>
        <span>{BUDGET_TIER_LABEL[o.budget_tier]}</span>
        <span className="tabular-nums">
          {`~${formatEurWhole(toCents(o.est_budget_eur))} budget (estimate)`}
        </span>
      </p>
      <p className="text-sm">{o.why_now}</p>
      {warning && (
        <p className="flex items-start gap-2 rounded-lg border border-severity-soft/30 bg-severity-soft/15 px-3 py-2 text-sm text-severity-soft">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {warning}
        </p>
      )}
      {RADAR_BUILD_LIVE && <BuildButton opportunityId={o.id} brand={o.brand} />}
    </li>
  );
}
