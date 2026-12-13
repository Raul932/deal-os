import type { Metadata } from "next";
import { io } from "next/cache";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { ContractSheet, type ContractDraft } from "@/components/contract/ContractSheet";
import { LoadError } from "@/components/LoadError";
import { ApiError, unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { isUnknownOrgError, loadErrorMessage, parseCreatorId } from "@/lib/creators";

export const metadata: Metadata = {
  title: "Contract draft · DealSeek",
  robots: { index: false, follow: false },
};

/** The deal's contract draft from `GET /api/offers/{id}/contract`, inside the selected organization. */
async function ContractView({ params }: { params: Promise<{ id: string }> }) {
  // Offer ids are positive integers, like creator ids.
  const offerId = parseCreatorId((await params).id);
  if (offerId === null) notFound();
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let draft: ContractDraft | null = null;
  let failure: unknown = null;
  try {
    draft = await unwrap(
      serverApi.GET("/api/offers/{offer_id}/contract", { params: { path: { offer_id: offerId } } }),
    );
  } catch (error) {
    failure = error;
  }
  // notFound() throws, so it is called outside the catch.
  if (failure instanceof ApiError && failure.status === 404 && !isUnknownOrgError(failure)) notFound();
  if (!draft) return <LoadError message={loadErrorMessage(failure)} />;
  return <ContractSheet draft={draft} />;
}

function SheetSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading the contract draft"
      className="mx-auto flex w-full max-w-3xl flex-col gap-4 rounded-lg border border-border bg-card p-10"
    >
      <div className="h-5 w-40 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="h-7 w-64 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="mt-4 h-40 animate-pulse rounded bg-muted motion-reduce:animate-none" />
    </div>
  );
}

/** The contract draft (#131): a light, printable sheet outside the console (no sidebar, no top bar). */
export default function Page(props: PageProps<"/contract/[id]">) {
  return (
    <main className="light-sheet min-h-screen bg-muted px-4 py-8 sm:py-12 print:bg-transparent print:p-0">
      <Suspense fallback={<SheetSkeleton />}>
        <ContractView params={props.params} />
      </Suspense>
    </main>
  );
}
