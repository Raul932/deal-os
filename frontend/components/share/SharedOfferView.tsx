import { io } from "next/cache";
import { notFound } from "next/navigation";

import { LoadError } from "@/components/LoadError";
import { ApiError, createApi, unwrap } from "@/lib/api";
import type { SharedOffer } from "@/lib/share";
import { AnswerForm } from "./AnswerForm";
import { SharedOfferSheet } from "./SharedOfferSheet";

// The share token is the key: the client view is read with no organization.
const publicApi = createApi(() => null);

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

/**
 * The client view of an offer from `GET /api/share/{token}`; `?print=1` prints it once. Under the
 * sheet, the client's answer (#131): accept, ask for changes, or the answer already given.
 */
export async function SharedOfferView({
  params,
  searchParams,
}: {
  params: Promise<{ token: string }>;
  searchParams: SearchParams;
}) {
  const [{ token }, query] = await Promise.all([params, searchParams]);
  // Request-time IO (backend): keep it out of the prerendered shell.
  await io();

  let offer: SharedOffer | null = null;
  let failure: unknown = null;
  try {
    offer = await unwrap(publicApi.GET("/api/share/{token}", { params: { path: { token } } }));
  } catch (error) {
    failure = error;
  }
  // notFound() throws, so it is called outside the catch.
  if (failure instanceof ApiError && failure.status === 404) notFound();
  // The reader is the client: no console advice ("start pnpm dev", "pick an organization").
  if (!offer) return <LoadError message="This offer can't be loaded right now. Try again in a moment." />;
  return (
    <div className="flex flex-col gap-6">
      <SharedOfferSheet offer={offer} autoPrint={query.print === "1"} />
      <AnswerForm token={token} offer={offer} />
    </div>
  );
}
