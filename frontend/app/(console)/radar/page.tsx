import { Suspense } from "react";
import { PageContainer, PageHeader } from "@/components/bits";
import { RadarSkeleton } from "@/components/radar/RadarSkeleton";
import { RadarTabs } from "@/components/radar/RadarTabs";
import { ScanButton } from "@/components/radar/ScanButton";

export default function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return (
    <PageContainer>
      <PageHeader
        eyebrow="Market Radar"
        title="Spot campaigns running on outside creators and pitch their competitors."
        lede="Sponsored posts grouped into campaigns, with who to pitch next."
        actions={<ScanButton />}
      />
      {/* The tabs read the URL and call the backend per request, so they stream in. */}
      <Suspense fallback={<RadarSkeleton />}>
        <RadarTabs searchParams={searchParams} />
      </Suspense>
    </PageContainer>
  );
}
