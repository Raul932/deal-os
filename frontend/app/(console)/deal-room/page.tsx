import { Suspense } from "react";

import { BriefIntake } from "@/components/BriefIntake";
import { DealRoomGate } from "@/components/DealRoomGate";
import { SetupListSkeleton } from "@/components/setup/SetupSkeletons";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Deal Room</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Turn an inbound brief into a priced offer with brand-safe creators.
        </p>
      </header>
      {/* The gate reads the org cookie and calls the backend per request, so it streams in. */}
      <Suspense fallback={<SetupListSkeleton label="the Deal Room" />}>
        <DealRoomGate>
          <BriefIntake />
        </DealRoomGate>
      </Suspense>
    </section>
  );
}
