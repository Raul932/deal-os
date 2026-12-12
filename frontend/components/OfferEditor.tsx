"use client";

import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useReducer, useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { buttonVariants } from "@/components/ui/button";
import { ApiError, api, unwrap } from "@/lib/api";
import { loadErrorMessage } from "@/lib/creators";
import type { OfferStatus } from "@/lib/deals";
import {
  benchEffectCents,
  differsFromRun,
  editsBody,
  initialState,
  offerReducer,
  priceCents,
  splitCreators,
  totals,
  unsavedCount,
  type Offer,
  type Tier,
} from "@/lib/offer-state";
import { InternalAssetCard } from "./InternalAssetCard";
import { OfferCreatorCard } from "./OfferCreatorCard";
import { OfferTotals } from "./OfferTotals";
import { Tier2SlotCard } from "./Tier2SlotCard";
import { TierSwitch } from "./TierSwitch";
import { BenchRow } from "./offer/BenchRow";
import { BlockedRow } from "./offer/BlockedRow";
import { BriefSummary } from "./offer/BriefSummary";
import { DealActivity } from "./offer/DealActivity";
import { DealHeader } from "./offer/DealHeader";
import { ShareActions } from "./offer/ShareActions";

const GRID = "grid gap-4 sm:grid-cols-2 2xl:grid-cols-3";
const LINES = "divide-y divide-border rounded-xl border border-border bg-card";

/** A refused save says why (the backend's 422 detail); anything else as a load error. */
function saveErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    const body = error.body;
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
    if (typeof detail === "string") return `Not saved: ${detail}`;
  }
  return `Not saved. ${loadErrorMessage(error)}`;
}

/**
 * The deal page. Toggles, Add and CPMs reprice on the client; Save sends the edits to the
 * backend, which reprices them with `pricing.py`. Tier 2 shows the same creators (same edits)
 * plus the Vault slots and owned events the backend picked.
 */
export function OfferEditor({ offer: loaded }: { offer: Offer }) {
  const [offer, setOffer] = useState(loaded);
  const [state, dispatch] = useReducer(offerReducer(offer), offer, initialState);
  const [tier, setTier] = useState<Tier>(1);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [status, setStatus] = useState<OfferStatus>(offer.status);
  const [statusBusy, setStatusBusy] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);

  const { editable, blocked } = splitCreators(offer);
  const inOffer = editable.filter((c) => state.creators[c.creator_id]?.included);
  const bench = editable.filter((c) => state.creators[c.creator_id]?.included === false);
  const { slots, internal_assets: events } = offer.tier2;
  const unsaved = unsavedCount(offer, state);

  async function save() {
    if (saving) return;
    setSaving(true);
    setSaveError(null);
    try {
      const next = await unwrap(
        api.PATCH("/api/offers/{offer_id}", {
          params: { path: { offer_id: offer.id } },
          body: { edits: editsBody(offer, state) },
        }),
      );
      setOffer(next);
      // The reducer of the next render holds the saved offer: back to its last save.
      dispatch({ type: "resetAll" });
    } catch (error) {
      // The edits stay on screen, still unsaved.
      setSaveError(saveErrorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  async function changeStatus(next: OfferStatus) {
    const before = status;
    if (next === before) return;
    setStatus(next);
    setStatusBusy(true);
    setStatusError(null);
    try {
      const saved = await unwrap(
        api.PATCH("/api/offers/{offer_id}", { params: { path: { offer_id: offer.id } }, body: { status: next } }),
      );
      // Only the status and the activity: unsaved creator edits stay as they are.
      setOffer((current) => ({ ...current, status: saved.status, events: saved.events, updated_at: saved.updated_at }));
      setStatus(saved.status);
    } catch (error) {
      setStatus(before);
      setStatusError(`Status not changed. ${loadErrorMessage(error)}`);
    } finally {
      setStatusBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-4">
        <DealHeader
          offer={offer}
          status={status}
          onStatus={(s) => void changeStatus(s)}
          statusBusy={statusBusy}
          actions={
            <>
              <Link
                href={`/deal-room?from=${offer.id}`}
                className={buttonVariants({ variant: "outline", className: "min-h-11 gap-2 px-4" })}
              >
                <RotateCcw aria-hidden />
                Edit brief and run again
              </Link>
              <ShareActions token={offer.share_token} unsaved={unsaved} />
            </>
          }
        />
        {statusError ? <ErrorNote message={statusError} /> : null}
        <BriefSummary offer={offer} />
        <div>
          <TierSwitch value={tier} onChange={setTier} />
        </div>
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="flex min-w-0 flex-col gap-10">
          <section aria-labelledby="in-offer" className="flex flex-col gap-4">
            <h2 id="in-offer" className="text-lg font-semibold">
              In the offer · {inOffer.length} {inOffer.length === 1 ? "creator" : "creators"}
            </h2>
            {editable.length === 0 ? (
              <p className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
                No creators fit this brief
              </p>
            ) : inOffer.length === 0 ? (
              <p className="rounded-xl border border-dashed border-border p-6 text-sm text-muted-foreground">
                No creator is in the offer. Add one from the Bench.
              </p>
            ) : (
              <div className={GRID}>
                {inOffer.map((c) => {
                  const edit = state.creators[c.creator_id];
                  if (!edit) return null;
                  const id = c.creator_id;
                  return (
                    <OfferCreatorCard
                      key={id}
                      variant="editable"
                      creator={c}
                      priceCents={priceCents(offer, state, id)}
                      edit={edit}
                      overBudgetAtRun={!c.included}
                      onToggle={() => dispatch({ type: "toggle", id })}
                      onCpmChange={(cpmEur) => dispatch({ type: "setCpm", id, cpmEur })}
                      onCpmReset={() => dispatch({ type: "resetCpm", id })}
                      onFeeChange={(feeEur) => dispatch({ type: "setFee", id, feeEur })}
                      onFeeReset={() => dispatch({ type: "resetFee", id })}
                    />
                  );
                })}
              </div>
            )}
          </section>

          {tier === 2 &&
            (slots.length === 0 && events.length === 0 ? (
              <p className="rounded-xl border border-border bg-card p-6 text-sm text-muted-foreground">
                {"No Vault slots or owned events fit this brief's Tier 2 budget"}
              </p>
            ) : (
              <>
                {slots.length > 0 && (
                  <section aria-labelledby="tier2-slots" className="flex flex-col gap-4">
                    <h2 id="tier2-slots" className="text-lg font-semibold">
                      Vault slots · {slots.length}
                    </h2>
                    <div className={GRID}>
                      {slots.map((s) => (
                        <Tier2SlotCard key={s.id} slot={s} brand={offer.brand} />
                      ))}
                    </div>
                  </section>
                )}
                {events.length > 0 && (
                  <section aria-labelledby="tier2-events" className="flex flex-col gap-4">
                    <h2 id="tier2-events" className="text-lg font-semibold">
                      Owned events · {events.length}
                    </h2>
                    <div className={GRID}>
                      {events.map((e) => (
                        <InternalAssetCard key={e.id} asset={e} />
                      ))}
                    </div>
                  </section>
                )}
              </>
            ))}

          {editable.length > 0 && (
            <section aria-labelledby="bench" className="flex flex-col gap-4">
              <h2 id="bench" className="text-lg font-semibold">
                Bench · {bench.length}
              </h2>
              {bench.length === 0 ? (
                <p className="text-sm text-muted-foreground">Everyone who fits is in the offer.</p>
              ) : (
                <ul className={LINES}>
                  {bench.map((c) => {
                    const id = c.creator_id;
                    return (
                      <BenchRow
                        key={id}
                        creator={c}
                        priceCents={priceCents(offer, state, id)}
                        effectCents={benchEffectCents(offer, state, id)}
                        onAdd={() => dispatch({ type: "toggle", id })}
                      />
                    );
                  })}
                </ul>
              )}
            </section>
          )}

          {blocked.length > 0 && (
            <section aria-labelledby="blocked" className="flex flex-col gap-4">
              <h2 id="blocked" className="text-lg font-semibold">
                Blocked · {blocked.length}
              </h2>
              <ul className={LINES}>
                {blocked.map((c) => (
                  <BlockedRow key={c.creator_id} creator={c} />
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* On wide screens the rail sticks beside the grid; on narrow ones it dissolves into the
            grid so the totals can stick to the bottom of the viewport. */}
        <div className="contents lg:sticky lg:top-6 lg:flex lg:flex-col lg:gap-6">
          <OfferTotals
            totals={totals(offer, state, tier)}
            blockedCount={blocked.length}
            unsaved={unsaved}
            saving={saving}
            saveError={saveError}
            differsFromRun={differsFromRun(offer, state)}
            onSave={() => void save()}
            onDiscard={() => {
              setSaveError(null);
              dispatch({ type: "resetAll" });
            }}
            onClearEdits={() => dispatch({ type: "clearEdits" })}
            className="sticky bottom-0 z-10 shadow-lg lg:static lg:shadow-none"
          />
          <DealActivity events={offer.events} />
        </div>
      </div>
    </div>
  );
}
