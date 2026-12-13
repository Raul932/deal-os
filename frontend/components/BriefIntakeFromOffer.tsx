import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { formFromOffer, formFromVault, type Sponsor } from "@/lib/brief-form";
import { parseCreatorId } from "@/lib/creators";
import type { Offer } from "@/lib/offer-state";
import { BriefIntake } from "./BriefIntake";

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

/** A search param given once, trimmed; "" when missing, repeated or blank. */
function param(value: string | string[] | undefined): string {
  return typeof value === "string" ? value.trim() : "";
}

/**
 * The Deal Room's brief box. `?from=<offer id>` opens it filled from that offer's brief and
 * competitors ("Edit brief and run again"), with no parse; no id, a bad one or an offer that
 * cannot be read gives the empty box. Without `from`, `?brand=…&category=…` opens a new brief
 * with that brand and category ("Start an offer with it" in the Vault, #142).
 */
export async function BriefIntakeFromOffer({ searchParams }: { searchParams: SearchParams }) {
  const query = await searchParams;
  // Offer ids are positive integers, like creator ids.
  const offerId = typeof query.from === "string" ? parseCreatorId(query.from) : null;
  if (offerId === null) {
    const brand = param(query.brand);
    const category = param(query.category);
    if (!brand && !category) return <BriefIntake />;
    return vaultBrief(brand, category || null);
  }
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let offer: Offer | null = null;
  try {
    offer = await unwrap(serverApi.GET("/api/offers/{offer_id}", { params: { path: { offer_id: offerId } } }));
  } catch {
    // An unknown id, another organization's offer or a backend failure: start empty.
  }
  // Keyed by offer, so opening another offer's brief starts a fresh form.
  return offer ? <BriefIntake key={offer.id} initialForm={formFromOffer(offer)} origin={{ kind: "offer", id: offer.id }} /> : <BriefIntake />;
}
/** The brief for a Vault slot, with the catalog read so a catalog brand brings its competitors. */
async function vaultBrief(brand: string, category: string | null) {
  await io();
  let catalog: Sponsor[] | null = null;
  try {
    catalog = await unwrap(serverApi.GET("/api/sponsors", { params: { query: { include_market: true } } }));
  } catch {
    // No catalog: the form says so, and the run uses the backend's.
  }
  // Keyed by brand and category, so another slot's link starts a fresh form.
  return (
    <BriefIntake
      key={`vault:${brand}:${category ?? ""}`}
      initialForm={formFromVault(brand, category, catalog)}
      origin={{ kind: "vault", brand }}
    />
  );
}
