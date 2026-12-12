import { io } from "next/cache";
import { notFound } from "next/navigation";
import { ApiError, unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { isUnknownOrgError, loadErrorMessage, parseCreatorId } from "@/lib/creators";
import type { Offer } from "@/lib/offer-state";
import { LoadError } from "./LoadError";
import { OfferEditor } from "./OfferEditor";

/** One offer from `GET /api/offers/{offer_id}`, inside the selected organization. */
export async function OfferView({ params }: { params: Promise<{ id: string }> }) {
  // Offer ids are positive integers, like creator ids.
  const offerId = parseCreatorId((await params).id);
  if (offerId === null) notFound();
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let offer: Offer | null = null;
  let failure: unknown = null;
  try {
    offer = await unwrap(
      serverApi.GET("/api/offers/{offer_id}", { params: { path: { offer_id: offerId } } }),
    );
  } catch (error) {
    failure = error;
  }
  // notFound() throws, so it is called outside the catch.
  if (failure instanceof ApiError && failure.status === 404 && !isUnknownOrgError(failure)) notFound();
  if (!offer) return <LoadError message={loadErrorMessage(failure)} />;
  return <OfferEditor offer={offer} />;
}
