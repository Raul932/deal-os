import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { formFromOffer } from "@/lib/brief-form";
import { parseCreatorId } from "@/lib/creators";
import type { Offer } from "@/lib/offer-state";
import { BriefIntake } from "./BriefIntake";

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

/**
 * The Deal Room's brief box. `?from=<offer id>` opens it filled from that offer's brief and
 * competitors ("Edit brief and run again"), with no parse; no id, a bad one or an offer that
 * cannot be read gives the empty box.
 */
export async function BriefIntakeFromOffer({ searchParams }: { searchParams: SearchParams }) {
  const from = (await searchParams).from;
  // Offer ids are positive integers, like creator ids.
  const offerId = typeof from === "string" ? parseCreatorId(from) : null;
  if (offerId === null) return <BriefIntake />;
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let offer: Offer | null = null;
  try {
    offer = await unwrap(serverApi.GET("/api/offers/{offer_id}", { params: { path: { offer_id: offerId } } }));
  } catch {
    // An unknown id, another organization's offer or a backend failure: start empty.
  }
  // Keyed by offer, so opening another offer's brief starts a fresh form.
  return offer ? <BriefIntake key={offer.id} initialForm={formFromOffer(offer)} /> : <BriefIntake />;
}
