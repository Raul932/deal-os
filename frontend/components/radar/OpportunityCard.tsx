import { CircleDot, CircleOff, TriangleAlert } from "lucide-react";
import { WritePitchButton } from "@/components/PitchModal";
import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import {
  BUDGET_TIER_LABEL,
  BUILD_LABEL,
  formatScore,
  OPPORTUNITY_KIND_LABEL,
  partnerWarning,
  type Opportunity,
} from "@/lib/radar";
import { BuildButton } from "./BuildButton";
import { ContactedLine } from "./ContactedLine";
import { ContactRow } from "./ContactRow";

/** A brand to pitch: the campaign brand itself, or a competitor while its rival's campaign runs. */
export function OpportunityCard({ opportunity: o }: { opportunity: Opportunity }) {
  const Status = o.is_active ? CircleDot : CircleOff;
  const warning = partnerWarning(o);
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-border bg-background p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold">{o.brand}</h3>
          <span
            className={
              o.kind === "same_brand"
                ? "rounded-full border border-primary/30 bg-primary/10 px-2.5 py-0.5 text-sm font-medium text-primary"
                : "rounded-full border border-border px-2.5 py-0.5 text-sm font-medium text-muted-foreground"
            }
          >
            {OPPORTUNITY_KIND_LABEL[o.kind]}
          </span>
        </div>
        <span className="text-sm font-semibold tabular-nums">{`Score ${formatScore(o.score)}`}</span>
      </div>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <Status aria-hidden className="size-4" />
          {o.is_active ? "Active now" : "Not advertising now"}
        </span>
        <span>{BUDGET_TIER_LABEL[o.budget_tier]}</span>
        <span className="tabular-nums">
          {o.est_budget_eur == null
            ? "Budget unknown"
            : `~${formatEurWhole(toCents(o.est_budget_eur))} budget (estimate)`}
        </span>
      </p>
      <p className="text-sm">{o.why_now}</p>
      {warning && (
        <p className="flex items-start gap-2 rounded-lg border border-severity-soft/30 bg-severity-soft/15 px-3 py-2 text-sm text-severity-soft">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {warning}
        </p>
      )}
      <ContactRow key={o.contact?.id ?? "none"} contact={o.contact} />
      <ContactedLine outreach={o.last_outreach} />
      <BuildButton
        opportunityId={o.id}
        brand={o.brand}
        label={BUILD_LABEL[o.kind]}
        beside={
          <WritePitchButton request={{ campaign_id: o.campaign_id, brand: o.brand }} brand={o.brand} warning={warning} />
        }
      />
    </li>
  );
}
