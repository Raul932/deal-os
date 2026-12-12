import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { groupOpportunities, type Campaign, type Opportunity } from "@/lib/radar";
import { BuildLockProvider } from "./BuildLock";
import { CampaignCard } from "./CampaignCard";
import { OpportunityCard } from "./OpportunityCard";

/** Campaigns found on outside creators, each with the competitors to pitch against it. */
export async function RadarFeed() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let campaigns: Campaign[];
  let opportunities: Opportunity[];
  try {
    [campaigns, opportunities] = await Promise.all([
      unwrap(serverApi.GET("/api/radar/campaigns")),
      unwrap(serverApi.GET("/api/radar/opportunities")),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  const { groups, orphans } = groupOpportunities(campaigns, opportunities);
  if (groups.length === 0 && orphans.length === 0) {
    return (
      <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
        <p className="font-medium">No campaigns found yet.</p>
      </div>
    );
  }

  return (
    <BuildLockProvider>
    <div className="flex flex-col gap-6">
      <div className="grid gap-6 xl:grid-cols-2">
        {groups.map((g) => (
          <CampaignCard key={g.campaign.id} group={g} />
        ))}
      </div>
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
    </div>
    </BuildLockProvider>
  );
}
