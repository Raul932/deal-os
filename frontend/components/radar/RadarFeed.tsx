import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import {
  groupOpportunities,
  type Campaign,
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

  const { groups, orphans } = groupOpportunities(campaigns, opportunities);
  const noCampaigns = groups.length === 0 && orphans.length === 0;
  if (noCampaigns && leads.length === 0 && leadsError === null) {
    return <NoCampaigns />;
  }

  return (
    <BuildLockProvider>
    <div className="flex flex-col gap-6">
      {noCampaigns ? (
        <NoCampaigns />
      ) : (
        <div className="grid gap-6 xl:grid-cols-2">
          {groups.map((g) => (
            <CampaignCard key={g.campaign.id} group={g} focused={g.campaign.id === campaign} />
          ))}
        </div>
      )}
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
              Posts and stories that look like ads but carry no paid label. Check the evidence
              before you contact the brand; they never count as campaigns.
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

function NoCampaigns() {
  return (
    <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
      <p className="font-medium">No campaigns found yet.</p>
    </div>
  );
}
