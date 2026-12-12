import { io } from "next/cache";

import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { OfferSummary } from "@/lib/deals";
import { DealHistoryList } from "./DealHistoryList";

/** The Deal Room's deal history from `GET /api/offers`, inside the selected organization. */
export async function DealHistory() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let deals: OfferSummary[] | null = null;
  let failure: unknown = null;
  try {
    deals = await unwrap(serverApi.GET("/api/offers"));
  } catch (error) {
    failure = error;
  }

  return (
    <section aria-labelledby="deals-heading" className="flex flex-col gap-4">
      <h2 id="deals-heading" className="text-lg font-semibold tracking-tight">
        Deals
      </h2>
      {deals === null ? (
        <LoadError message={loadErrorMessage(failure)} />
      ) : deals.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
          No deals yet. Paste a brief above to build the first offer.
        </p>
      ) : (
        <DealHistoryList deals={deals} />
      )}
    </section>
  );
}
