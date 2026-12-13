import { CreatorAvatar } from "@/components/CreatorAvatar";
import { EvidenceButton } from "@/components/EvidenceButton";
import { formatViews } from "@/lib/creators";
import { EXPOSURE_TYPE_LABEL } from "@/lib/exposure";
import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import { cn } from "@/lib/utils";
import {
  formatCampaignViews,
  formatDateRange,
  PLATFORM_LABEL,
  rosterNote,
  SPEND_FLOOR_NOTE,
  type CampaignGroup,
} from "@/lib/radar";
import { FocusCampaign } from "./FocusCampaign";
import { OpportunityCard } from "./OpportunityCard";
import { SpendEstimate } from "./SpendEstimate";

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * A brand's campaign on outside creators, with the brand itself and its competitors to pitch.
 * `focused`: opened from the "Ads this week" wall (#165): highlighted, scrolled to and focused.
 */
export function CampaignCard({
  group: { campaign: c, opportunities },
  focused = false,
}: {
  group: CampaignGroup;
  focused?: boolean;
}) {
  const id = `campaign-${c.id}`;
  const roster = rosterNote(c);
  // Roster creators first, so a mixed cluster shows our own creators at a glance (#166).
  const creators = [...c.creators].sort((a, b) => Number(b.is_roster) - Number(a.is_roster));
  return (
    <article
      id={id}
      tabIndex={focused ? -1 : undefined}
      aria-current={focused ? "true" : undefined}
      className={cn(
        "flex scroll-mt-6 flex-col gap-5 rounded-xl border border-border bg-card p-5",
        focused && "border-foreground outline-none ring-2 ring-ring ring-offset-2 ring-offset-background",
      )}
    >
      {focused && <FocusCampaign targetId={id} />}
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">{c.brand}</h2>
          {c.brand_is_partner ? (
            <span className="rounded-full border border-border px-2.5 py-0.5 text-sm font-medium text-muted-foreground">
              Catalog partner
            </span>
          ) : null}
        </div>
        <p className="text-sm text-muted-foreground">
          {`${capitalize(c.category.replaceAll("_", " "))} · ${formatDateRange(c.first_seen, c.last_seen)}${roster ? ` · ${roster}` : ""}`}
        </p>
      </header>

      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm tabular-nums">
        <div>
          <dt className="sr-only">Views</dt>
          <dd>{formatCampaignViews(c)}</dd>
        </div>
        <div>
          <dt className="sr-only">Spend</dt>
          <dd>
            {c.est_spend_eur == null ? (
              "Spend unknown"
            ) : (
              <SpendEstimate
                label={`~${formatEurWhole(toCents(c.est_spend_eur))} ${c.spend_is_floor ? "spend floor" : "spend"} (estimate)`}
                note={c.spend_is_floor ? SPEND_FLOOR_NOTE : undefined}
              />
            )}
          </dd>
        </div>
      </dl>

      <p className="text-sm">{c.angle_summary}</p>

      {c.key_messages.length > 0 && (
        <ul aria-label="Key messages" className="flex flex-wrap gap-2">
          {c.key_messages.map((m) => (
            <li key={m} className="rounded-full border border-border px-3 py-1 text-sm">
              {m}
            </li>
          ))}
        </ul>
      )}

      <ul aria-label="Creators" className="flex flex-wrap gap-4">
        {creators.map((cr) => (
          <li key={cr.creator_id} className="flex items-center gap-2 text-sm">
            <CreatorAvatar name={cr.name} src={cr.avatar_url} size="md" />
            <span className="flex flex-col">
              <span className="inline-flex flex-wrap items-center gap-2 font-medium">
                {cr.name}
                {cr.is_roster ? <span className="rounded-full border border-border px-2.5 py-0.5 text-sm font-medium text-muted-foreground">Roster</span> : null}
              </span>
              <span className="text-muted-foreground">
                {cr.views == null
                  ? "Views unknown"
                  : `${c.views_estimated ? "~" : ""}${formatViews(cr.views)} views`}
              </span>
            </span>
          </li>
        ))}
      </ul>

      {c.evidence.length > 0 && (
        <section aria-label="Evidence" className="flex flex-col gap-2">
          <p className="text-sm font-semibold">Evidence</p>
          <ul className="flex flex-col gap-2">
            {c.evidence.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center justify-between gap-3 text-sm">
                <span className="inline-flex flex-wrap items-center gap-2">
                  {`${e.creator_name} · ${PLATFORM_LABEL[e.platform] ?? e.platform}`}
                  {e.is_story ? (
                    <span className="rounded-full border border-border px-2.5 py-0.5 text-sm font-medium text-muted-foreground">
                      Story
                    </span>
                  ) : null}
                </span>
                <EvidenceButton exposure={e} label={EXPOSURE_TYPE_LABEL[e.exposure_type]} />
              </li>
            ))}
          </ul>
        </section>
      )}

      {opportunities.length > 0 && (
        <section aria-label={`Who to pitch after ${c.brand}'s campaign`} className="flex flex-col gap-3">
          <p className="text-sm font-semibold">Who to pitch</p>
          <ul className="flex flex-col gap-3">
            {opportunities.map((o) => (
              <OpportunityCard key={o.id} opportunity={o} />
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
