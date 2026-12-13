import { io } from "next/cache";

import { SectionTitle } from "@/components/bits";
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

  // The list carries its own heading, with the count of the rows it shows.
  if (deals !== null) return <DealHistoryList deals={deals} />;
  return (
    <section aria-labelledby="deals-heading" className="flex flex-col gap-4">
      <SectionTitle>
        <span id="deals-heading">Deals</span>
      </SectionTitle>
      <LoadError message={loadErrorMessage(failure)} />
    </section>
  );
}
