import { ExternalLink, Image as ImageIcon, ShieldQuestion } from "lucide-react";
import {
  formatDateRange,
  formatTimeRange,
  LEAD_NOTICE,
  leadItemIds,
  PLATFORM_LABEL,
  seriesLabel,
  type RadarLead,
} from "@/lib/radar";
import { ContactRow } from "./ContactRow";
import { LeadActions } from "./LeadActions";

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const LINK =
  "inline-flex min-h-11 items-center gap-1.5 rounded-lg px-1 font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50";

/**
 * A brand that watchlist creators seem to promote without a paid label (#114). The rep checks
 * the evidence, then confirms it as paid (a campaign at the next scan) or dismisses it (#161).
 * Nothing here builds or pitches. A creator's stories of one day show as one series row.
 */
export function LeadCard({ lead }: { lead: RadarLead }) {
  const dates = formatDateRange(lead.first_seen, lead.last_seen);
  const subtitle = lead.category ? `${capitalize(lead.category.replaceAll("_", " "))} · ${dates}` : dates;
  return (
    <article className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-lg font-semibold">{lead.brand}</h3>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-severity-soft/30 bg-severity-soft/15 px-2.5 py-1 text-sm font-medium text-severity-soft">
            <ShieldQuestion aria-hidden className="size-4" />
            {LEAD_NOTICE}
          </span>
        </div>
        <p className="text-sm text-muted-foreground">{`${subtitle} · ${lead.creators.join(", ")}`}</p>
      </header>

      <ul aria-label="Suspected ads" className="flex flex-col gap-3">
        {lead.evidence.map((e) => {
          const series = e.content_item_ids.length > 1;
          return (
            <li key={e.content_item_id} className="flex flex-col gap-1 text-sm">
              <span className="inline-flex flex-wrap items-center gap-2">
                <span className="font-medium">{`${e.creator_name} · ${PLATFORM_LABEL[e.platform] ?? e.platform}`}</span>
                {e.is_story ? (
                  <span className="rounded-full border border-border px-2.5 py-0.5 text-sm font-medium text-muted-foreground">
                    {series ? seriesLabel(e.content_item_ids.length) : "Story"}
                  </span>
                ) : null}
                {series && e.last_posted_at ? (
                  <span className="text-muted-foreground tabular-nums">
                    {formatTimeRange(e.posted_at, e.last_posted_at)}
                  </span>
                ) : null}
              </span>
              {e.reason ? <p className="text-muted-foreground">{e.reason}</p> : null}
              <span className="flex flex-wrap gap-x-4">
                <a href={e.url} target="_blank" rel="noreferrer" className={LINK}>
                  {series ? "Open first story" : e.is_story ? "Open story" : "Open post"}
                  <ExternalLink aria-hidden className="size-4" />
                </a>
                {e.screenshot_url ? (
                  <a href={e.screenshot_url} target="_blank" rel="noreferrer" className={LINK}>
                    Screenshot
                    <ImageIcon aria-hidden className="size-4" />
                  </a>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>

      <ContactRow key={lead.contact?.id ?? "none"} contact={lead.contact} />

      <LeadActions brand={lead.brand} ids={leadItemIds(lead)} />
    </article>
  );
}
