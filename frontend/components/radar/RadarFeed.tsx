import { ChevronRight } from "lucide-react";
import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import {
  groupOpportunities,
  splitByAge,
  type Campaign,
  type CampaignGroup,
  type Opportunity,
  type RadarLead,
} from "@/lib/radar";
import { BuildLockProvider } from "./BuildLock";
import { CampaignCard } from "./CampaignCard";
import { LeadCard } from "./LeadCard";
import { OpportunityCard } from "./OpportunityCard";

/**
 * Campaigns found on outside creators, each with the brand itself and its competitors to
 * pitch, then the unconfirmed leads: suspected ads with no paid label (#114). `campaign`
 * focuses that campaign's card, opened from the "Ads this week" wall (#165).
 */
export async function RadarFeed({ campaign }: { campaign?: number } = {}) {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let campaigns: Campaign[];
  let opportunities: Opportunity[];
  // The leads are extra: a failed leads request must not hide the confirmed campaigns.
  const leadsRequest = unwrap(serverApi.GET("/api/radar/leads")).then(
    (list): { leads: RadarLead[]; error: string | null } => ({ leads: list, error: null }),
    (error: unknown) => ({ leads: [] as RadarLead[], error: loadErrorMessage(error) }),
  );
  try {
    [campaigns, opportunities] = await Promise.all([
      unwrap(serverApi.GET("/api/radar/campaigns")),
      unwrap(serverApi.GET("/api/radar/opportunities")),
    ]);
  } catch (error) {
    await leadsRequest;
    return <LoadError message={loadErrorMessage(error)} />;
  }
  const { leads, error: leadsError } = await leadsRequest;

  // The backend ranks the campaigns (best score, then newest); both parts keep that order.
  const { groups, orphans } = groupOpportunities(campaigns, opportunities);
  const { recent, earlier } = splitByAge(groups, new Date());
  const noCampaigns = groups.length === 0 && orphans.length === 0;
  if (noCampaigns && leads.length === 0 && leadsError === null) {
    return <NoCampaigns />;
  }

  return (
    <BuildLockProvider>
    <div className="flex flex-col gap-6">
      {noCampaigns ? (
        <NoCampaigns />
      ) : recent.length > 0 ? (
        <CampaignGrid groups={recent} focus={campaign} />
      ) : groups.length > 0 ? (
        <p className="text-sm text-muted-foreground">No campaigns in the last 30 days.</p>
      ) : null}
      {earlier.length > 0 && <EarlierCampaigns groups={earlier} focus={campaign} />}
      {orphans.length > 0 && (
        <section aria-label="Other opportunities" className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Other opportunities</h2>
          <ul className="grid gap-3 xl:grid-cols-2">
            {orphans.map((o) => (
              <OpportunityCard key={o.id} opportunity={o} />
            ))}
          </ul>
        </section>
      )}
      {leadsError !== null && (
        <section aria-label="Unconfirmed leads" className="flex flex-col gap-1">
          <h2 className="text-lg font-semibold">Unconfirmed leads</h2>
          <p role="alert" className="text-sm text-destructive">
            {`Could not load the unconfirmed leads: ${leadsError}`}
          </p>
        </section>
      )}
      {leads.length > 0 && (
        <section aria-label="Unconfirmed leads" className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <h2 className="text-lg font-semibold">Unconfirmed leads</h2>
            <p className="max-w-prose text-sm text-muted-foreground">
              Posts and stories that look like ads but carry no paid label. Check the evidence,
              then confirm a lead as paid (it becomes a campaign at the next scan) or dismiss it.
            </p>
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            {leads.map((lead) => (
              <LeadCard key={lead.brand} lead={lead} />
            ))}
          </div>
        </section>
      )}
    </div>
    </BuildLockProvider>
  );
}

function CampaignGrid({
  groups,
  focus,
}: {
  groups: readonly CampaignGroup[];
  focus: number | undefined;
}) {
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      {groups.map((g) => (
        <CampaignCard key={g.campaign.id} group={g} focused={g.campaign.id === focus} />
      ))}
    </div>
  );
}

/** Campaigns whose last post is more than 30 days old, closed until the rep opens them (#166). */
function EarlierCampaigns({
  groups,
  focus,
}: {
  groups: readonly CampaignGroup[];
  focus: number | undefined;
}) {
  return (
    // Open when it holds the campaign opened from the "Ads this week" wall (#165).
    <details open={groups.some((g) => g.campaign.id === focus)} className="group flex flex-col gap-3">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          aria-hidden
          className="size-4 shrink-0 transition-transform group-open:rotate-90 motion-reduce:transition-none"
        />
        <span className="text-lg font-semibold">{`Earlier (${groups.length})`}</span>
      </summary>
      <div className="flex flex-col gap-3 pt-2">
        <p className="text-sm text-muted-foreground">Last post more than 30 days ago.</p>
        <CampaignGrid groups={groups} focus={focus} />
      </div>
    </details>
  );
}

function NoCampaigns() {
  return (
    <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
      <p className="font-medium">No campaigns found yet.</p>
    </div>
  );
}
