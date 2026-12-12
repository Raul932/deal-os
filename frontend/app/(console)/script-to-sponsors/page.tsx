import { Suspense } from "react";
import { MockDataBanner } from "@/components/MockDataBanner";
import { ProductionResults } from "@/components/production/ProductionResults";
import { ProductionSkeleton } from "@/components/production/ProductionSkeleton";

// The draft shows the stub's production. Phase 3's intake routes to the new production instead.
const DRAFT_PRODUCTION_ID = 1;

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
        <MockDataBanner />
      </header>
      {/* The results call the backend per request, so they stream in. */}
      <Suspense fallback={<ProductionSkeleton />}>
        <ProductionResults productionId={DRAFT_PRODUCTION_ID} />
      </Suspense>
    </section>
  );
}
