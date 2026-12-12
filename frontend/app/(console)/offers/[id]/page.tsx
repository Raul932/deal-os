import { Suspense } from "react";
import { OfferSkeleton } from "@/components/OfferSkeleton";
import { OfferView } from "@/components/OfferView";

/** Where a Deal Room run lands: the Tier 1 offer, editable on the client. */
export default function Page(props: PageProps<"/offers/[id]">) {
  return (
    // The id is a runtime param and the offer is fetched per request: both stream in.
    <Suspense fallback={<OfferSkeleton />}>
      <OfferView params={props.params} />
    </Suspense>
  );
}
