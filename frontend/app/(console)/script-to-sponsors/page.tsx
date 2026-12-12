import { Suspense } from "react";
import { MockDataBanner } from "@/components/MockDataBanner";
import { IntakeSkeleton } from "@/components/production/IntakeSkeleton";
import { ScriptIntakeLoader } from "@/components/production/ScriptIntakeLoader";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="flex max-w-2xl flex-col gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Script-to-Sponsors</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Find sponsor moments in a production script and price them.
          </p>
        </div>
        {/* The upload is real; the analysis behind Analyze is the backend's stub until #25. */}
        <MockDataBanner />
      </header>
      {/* Own brands and roster are read per request, so the intake streams in. */}
      <Suspense fallback={<IntakeSkeleton />}>
        <ScriptIntakeLoader />
      </Suspense>
    </section>
  );
}
