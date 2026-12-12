import { notFound } from "next/navigation";

import { parseCreatorId } from "@/lib/creators";
import { ProductionResults } from "./ProductionResults";

/** Where an intake run lands: the production's results, by the ID in the URL. */
export async function ProductionPage({ params }: { params: Promise<{ id: string }> }) {
  // Any positive whole number, the same rule as creator and offer IDs.
  const productionId = parseCreatorId((await params).id);
  if (productionId === null) notFound();
  return <ProductionResults productionId={productionId} />;
}
