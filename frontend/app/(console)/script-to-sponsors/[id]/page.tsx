import { ChevronLeft } from "lucide-react";
import { PageContainer } from "@/components/bits";
import Link from "next/link";
import { Suspense } from "react";
import { ProductionPage } from "@/components/production/ProductionPage";
import { ProductionSkeleton } from "@/components/production/ProductionSkeleton";

/** One production's analysis, read live from the backend. */
export default function Page(props: PageProps<"/script-to-sponsors/[id]">) {
  return (
    <PageContainer>
      <header className="flex max-w-2xl flex-col gap-4">
        <Link
          href="/script-to-sponsors"
          className="inline-flex min-h-11 w-fit items-center gap-1 rounded-lg pr-2 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <ChevronLeft aria-hidden className="size-4" />
          Script-to-Sponsors
        </Link>
      </header>
      {/* The id is a runtime param and the analysis is fetched per request: both stream in. */}
      <Suspense fallback={<ProductionSkeleton />}>
        <ProductionPage params={props.params} />
      </Suspense>
    </PageContainer>
  );
}
