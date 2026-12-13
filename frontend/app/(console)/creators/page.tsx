import { Suspense } from "react";
import { PageContainer, PageHeader } from "@/components/bits";
import { CreatorList } from "@/components/CreatorList";
import { CreatorListSkeleton } from "@/components/CreatorSkeletons";

export default function Page(props: PageProps<"/creators">) {
  return (
    <PageContainer>
      <PageHeader
        eyebrow="Creators"
        title="The roster and market creators."
        lede="With metrics and what is in each creator's brand ledger."
      />
      {/* The list reads the org cookie and the URL's filters, and calls the backend per request,
          so it streams in. */}
      <Suspense fallback={<CreatorListSkeleton />}>
        <CreatorList searchParams={props.searchParams} />
      </Suspense>
    </PageContainer>
  );
}
