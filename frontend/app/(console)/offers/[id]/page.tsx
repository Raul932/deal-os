import { notFound } from "next/navigation";
import { Suspense } from "react";
import { WorkspacePlaceholder } from "@/components/WorkspacePlaceholder";
import { parseCreatorId } from "@/lib/creators";

/** Where a Deal Room run lands. Placeholder until the offer view (#13) replaces it. */
export default function Page(props: PageProps<"/offers/[id]">) {
  return (
    // The id is a runtime param: it streams in under Suspense.
    <Suspense fallback={null}>
      <OfferPlaceholder params={props.params} />
    </Suspense>
  );
}

async function OfferPlaceholder({ params }: { params: Promise<{ id: string }> }) {
  // Offer ids are positive integers, like creator ids.
  const id = parseCreatorId((await params).id);
  if (id === null) notFound();
  return <WorkspacePlaceholder title={`Offer #${id}`} description="The offer view comes in #13." />;
}
