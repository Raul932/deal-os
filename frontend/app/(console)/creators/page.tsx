import { Suspense } from "react";
import { CreatorList } from "@/components/CreatorList";
import { CreatorListSkeleton } from "@/components/CreatorSkeletons";

export default function Page(props: PageProps<"/creators">) {
  return (
    <section className="flex flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Creators</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          The roster and market creators, with metrics and what is in each creator&apos;s brand ledger.
        </p>
      </header>
      {/* The list reads the org cookie and the URL's filters, and calls the backend per request,
          so it streams in. */}
      <Suspense fallback={<CreatorListSkeleton />}>
        <CreatorList searchParams={props.searchParams} />
      </Suspense>
    </section>
  );
}
