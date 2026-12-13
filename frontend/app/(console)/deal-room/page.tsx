import { Suspense } from "react";

import { BriefIntakeFromOffer } from "@/components/BriefIntakeFromOffer";
import { DealRoomGate } from "@/components/DealRoomGate";
import { DealHistory } from "@/components/deals/DealHistory";
import { DealHistorySkeleton } from "@/components/deals/DealHistorySkeleton";
import { SetupListSkeleton } from "@/components/setup/SetupSkeletons";

export default function Page(props: PageProps<"/deal-room">) {
  return (
    <section className="flex flex-col gap-8">
      <header className="max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Deal Room</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Turn an inbound brief into a priced offer with brand-safe creators, and keep every deal in one place.
        </p>
      </header>
      {/* The gate reads the org cookie and calls the backend per request, so it streams in. */}
      <Suspense fallback={<SetupListSkeleton label="the Deal Room" />}>
        <DealRoomGate>
          {/* `?from=<offer id>` opens the brief filled from that offer, to run it again;
              `?brand=…&category=…` opens a new brief for a Vault slot ("Start an offer with it"). */}
          <BriefIntakeFromOffer searchParams={props.searchParams} />
          {/* Its own boundary: the brief box works while the history loads, or if it fails. */}
          <Suspense fallback={<DealHistorySkeleton />}>
            <DealHistory />
          </Suspense>
        </DealRoomGate>
      </Suspense>
    </section>
  );
}
