import type { Metadata } from "next";
import { Suspense } from "react";

import { SharedOfferView } from "@/components/share/SharedOfferView";

export const metadata: Metadata = {
  title: "Offer · DealSeek",
  // A client link is private to whoever holds it.
  robots: { index: false, follow: false },
};

function SheetSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading the offer"
      className="mx-auto flex w-full max-w-3xl flex-col gap-4 rounded-lg border border-border bg-card p-10"
    >
      <div className="h-3 w-48 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="h-7 w-64 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="mt-4 h-40 animate-pulse rounded bg-muted motion-reduce:animate-none" />
    </div>
  );
}

/** The client link: a light, printable sheet outside the console (no sidebar, no top bar). */
export default function Page(props: PageProps<"/share/[token]">) {
  return (
    <main className="light-sheet min-h-screen bg-muted px-4 py-8 sm:py-12 print:bg-transparent print:p-0">
      {/* The token is a runtime param and the offer is fetched per request: both stream in. */}
      <Suspense fallback={<SheetSkeleton />}>
        <SharedOfferView params={props.params} searchParams={props.searchParams} />
      </Suspense>
    </main>
  );
}
