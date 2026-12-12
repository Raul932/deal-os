import { Suspense } from "react";
import { RadarFeed } from "@/components/radar/RadarFeed";
import { RadarSkeleton } from "@/components/radar/RadarSkeleton";
import { ScanButton } from "@/components/radar/ScanButton";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="text-2xl font-semibold tracking-tight">Market Radar</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Spot campaigns running on outside creators and pitch their competitors.
          </p>
        </div>
        <ScanButton />
      </header>
      {/* The feed calls the backend per request, so it streams in. */}
      <Suspense fallback={<RadarSkeleton />}>
        <RadarFeed />
      </Suspense>
    </section>
  );
}
