import { Suspense } from "react";

import { BriefIntakeFromOffer } from "@/components/BriefIntakeFromOffer";
import { PageContainer, PageHeader } from "@/components/bits";
import { DealRoomGate } from "@/components/DealRoomGate";
import { DealHistory } from "@/components/deals/DealHistory";
import { DealHistorySkeleton } from "@/components/deals/DealHistorySkeleton";
import { SetupListSkeleton } from "@/components/setup/SetupSkeletons";

export default function Page(props: PageProps<"/deal-room">) {
  return (
    // v0's grid floor behind the whole page: cancels main's padding, then puts v0's back.
    <div className="grid-floor -mx-4 -my-8 min-h-full px-4 py-8 md:-mx-8 md:px-8 md:py-12">
      <PageContainer size="6xl" className="gap-10">
        <PageHeader
          eyebrow="Deal Room"
          title="From inbound brief to priced, brand-safe offer."
          lede="Turn an inbound brief into a priced offer with brand-safe creators, and keep every deal in one place."
        />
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
      </PageContainer>
    </div>
  );
}
