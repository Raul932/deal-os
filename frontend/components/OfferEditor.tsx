"use client";

import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useReducer, useRef, useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { buttonVariants } from "@/components/ui/button";
import { ApiError, api, unwrap } from "@/lib/api";
import { loadErrorMessage } from "@/lib/creators";
import { termLines } from "@/lib/deal-terms";
import type { OfferStatus } from "@/lib/deals";
import type { BrandOutreach } from "@/lib/radar";
import {
  assetRole,
  creatorRole,
  servesStage,
  servingCount,
  slotRole,
  type FunnelStage,
} from "@/lib/funnel";
import {
  benchEffectCents,
  creatorCpmCents,
  differsFromRun,
  editsBody,
  highCpm,
  initialState,
  offerReducer,
  packageCents,
  priceCents,
  splitCreators,
  totals,
  unitPriceCents,
  unsavedCount,
  type Offer,
  type Tier,
} from "@/lib/offer-state";
import { InternalAssetCard } from "./InternalAssetCard";
import { OfferCreatorCard } from "./OfferCreatorCard";
import { OfferTotals } from "./OfferTotals";
import { WritePitchButton } from "./PitchModal";
import { Tier2SlotCard } from "./Tier2SlotCard";
import { TierSwitch } from "./TierSwitch";
import { BenchRow } from "./offer/BenchRow";
import { BlockedRow } from "./offer/BlockedRow";
import { BriefSummary } from "./offer/BriefSummary";
import { ClientAnswerBanner, WonLockNote } from "./offer/ClientAnswerBanner";
import { DealActivity } from "./offer/DealActivity";
import { DealHeader } from "./offer/DealHeader";
import { DealTermsPanel } from "./offer/DealTermsPanel";
import { ResultsSection } from "./offer/ResultsSection";
import { ShareActions } from "./offer/ShareActions";

const GRID = "grid gap-4 sm:grid-cols-2 2xl:grid-cols-3";
const LINES = "divide-y divide-border rounded-xl border border-border bg-card";

/** A refused save says why (the backend's 422 detail); anything else as a load error. */
function saveErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    const body = error.body;
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
    if (typeof detail === "string") return `Not saved: ${detail}`;
    // FastAPI's own validation: a list of { loc, msg }. Say each reason.
    if (Array.isArray(detail)) {
      const reasons = detail.flatMap((item: unknown) => {
        if (!item || typeof item !== "object" || typeof (item as { msg?: unknown }).msg !== "string") return [];
        const { loc, msg } = item as { loc?: unknown; msg: string };
        const field = Array.isArray(loc) && loc.length > 0 ? String(loc[loc.length - 1]) : null;
        return [field ? `${field}: ${msg}` : msg];
      });
      if (reasons.length > 0) return `Not saved: ${reasons.join("; ")}`;
    }
  }
  return `Not saved. ${loadErrorMessage(error)}`;
}

/**
 * The deal page. Toggles, Add, CPMs, fees, deliverable quantities and the deal terms reprice on the
 * client; Save sends the edits and the terms to the backend, which reprices them with `pricing.py`. Tier 2 shows the same creators (same edits)
 * plus the Vault slots, owned events and catalog tracks the backend picked.
 *
 * A Won deal is locked (#131): switches, sliders, fees, deliverables, Add and the terms are
 * disabled and Save is hidden until the status goes back to Sent or Draft. The client's answer on
 * the link shows above the brief.
 *
 * Once the saved status is Won, the Results section (#131 Part C) opens above the terms: the
 * landing page, each creator's tracked link and promo code, and the proof check of their post.
 */
export function OfferEditor({
  offer: loaded,
  contacted = null,
}: {
  offer: Offer;
  /** The brand's newest outreach (#160), for the header's "Contacted" line. */
  contacted?: BrandOutreach | null;
}) {
  const router = useRouter();
  const [offer, setOffer] = useState(loaded);
  const [seen, setSeen] = useState(loaded);
  const [state, dispatch] = useReducer(offerReducer(offer), offer, initialState);
  const [tier, setTier] = useState<Tier>(1);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [pendingStatus, setPendingStatus] = useState<OfferStatus | null>(null);
  const [statusBusy, setStatusBusy] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  // Refs, not state: a double click must not start a second request before the re-render.
  const savingRef = useRef(false);
  const statusRef = useRef(false);
  const saveAbort = useRef<AbortController | null>(null);
  const statusAbort = useRef<AbortController | null>(null);

  const { editable, blocked } = splitCreators(offer);
  const inOffer = editable.filter((c) => state.creators[c.creator_id]?.included);
  const bench = editable.filter((c) => state.creators[c.creator_id]?.included === false);
  const { slots, internal_assets: assets } = offer.tier2;
  const events = assets.filter((a) => a.kind !== "music_sync");
  const tracks = assets.filter((a) => a.kind === "music_sync");
  const unsaved = unsavedCount(offer, state);
  const status = pendingStatus ?? offer.status;
  const locked = status === "won";
  const answer = offer.answer ?? null;
  const terms = termLines(state.terms, offer.term_options);
  const shown = totals(offer, state, tier);
  // A creator's CPM against the offer CPM on screen (#131): shown only, never used to pick.
  const cpmOf = (id: number) => {
    const cpm = creatorCpmCents(offer, state, id);
    return { cpmCents: cpm, highCpm: highCpm(offer, cpm, shown.cpmCents) };
  };
  // Each line's funnel role against the brief's stage (#131): shown only, never used to pick.
  const stage = offer.parsed_brief.objective_stage ?? null;
  const roleOf = (role: FunnelStage | null) => ({ role, serves: servesStage(role, stage) });
  const serving = servingCount(offer, state, tier);

  // A new offer from the server (router.refresh, or coming back to a page kept alive in
  // Activity) replaces the page, but never over unsaved edits or a request in flight.
  if (loaded !== seen && unsaved === 0 && !saving && !statusBusy) {
    setSeen(loaded);
    setOffer(loaded);
    dispatch({ type: "load", offer: loaded });
  }

  // Leaving the page, or hiding it in Activity, stops any request and drops its stale result.
  useEffect(
    () => () => {
      saveAbort.current?.abort();
      statusAbort.current?.abort();
      saveAbort.current = null;
      statusAbort.current = null;
      savingRef.current = false;
      statusRef.current = false;
      setSaving(false);
      setStatusBusy(false);
      setPendingStatus(null);
      setSaveError(null);
      setStatusError(null);
    },
    [],
  );

  // Reloading or closing the tab with unsaved edits asks first.
  useEffect(() => {
    if (unsaved === 0) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  async function save() {
    if (savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setSaveError(null);
    // What is sent is what the screen showed now; later edits stay unsaved.
    const sent = state;
    const controller = new AbortController();
    saveAbort.current = controller;
    try {
      const next = await unwrap(
        api.PATCH("/api/offers/{offer_id}", {
          params: { path: { offer_id: offer.id } },
          body: { edits: editsBody(offer, sent), terms: sent.terms },
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      setOffer(next);
      dispatch({ type: "saved", sent, offer: next });
      router.refresh();
    } catch (error) {
      if (controller.signal.aborted) return;
      // The edits stay on screen, still unsaved.
      setSaveError(saveErrorMessage(error));
    } finally {
      if (!controller.signal.aborted) {
        savingRef.current = false;
        setSaving(false);
      }
    }
  }

  async function changeStatus(next: OfferStatus) {
    if (next === status || statusRef.current) return;
    statusRef.current = true;
    setPendingStatus(next);
    setStatusBusy(true);
    setStatusError(null);
    const controller = new AbortController();
    statusAbort.current = controller;
    try {
      const saved = await unwrap(
        api.PATCH("/api/offers/{offer_id}", {
          params: { path: { offer_id: offer.id } },
          body: { status: next },
          signal: controller.signal,
        }),
      );
      if (controller.signal.aborted) return;
      // Only the status and the activity: unsaved creator edits stay as they are.
      // Leaving Won clears the client's accept (#131), so the answer comes back too.
      setOffer((current) => ({
        ...current,
        status: saved.status,
        events: saved.events,
        updated_at: saved.updated_at,
        answer: saved.answer,
      }));
      setPendingStatus(null);
      router.refresh();
    } catch (error) {
      if (controller.signal.aborted) return;
      setPendingStatus(null);
      setStatusError(`Status not changed. ${loadErrorMessage(error)}`);
    } finally {
      if (!controller.signal.aborted) {
        statusRef.current = false;
        setStatusBusy(false);
      }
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
          contacted={contacted}
          actions={
            <>
              <Link
                href={`/deal-room?from=${offer.id}`}
                className={buttonVariants({ variant: "outline", className: "min-h-11 gap-2 px-4" })}
              >
                <RotateCcw aria-hidden />
                Edit brief and run again
              </Link>
              <WritePitchButton request={{ offer_id: offer.id }} brand={offer.brand} unsaved={unsaved} />
              <ShareActions offerId={offer.id} token={offer.share_token} unsaved={unsaved} />
            </>
          }
        />
        {statusError ? <ErrorNote message={statusError} /> : null}
        {answer ? <ClientAnswerBanner answer={answer} /> : null}
        {locked && answer?.kind !== "accepted" ? <WonLockNote /> : null}
        <BriefSummary offer={offer} />
        <div>
          <TierSwitch value={tier} onChange={setTier} />
        </div>
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="flex min-w-0 flex-col gap-10">
          {offer.status === "won" ? (
            <ResultsSection
              offer={offer}
              onOffer={(update) => {
                // Only the landing page, the tracking and the reports: unsaved edits stay.
                setOffer((current) => {
                  const next = update(current);
                  return { ...current, landing_url: next.landing_url, tracking: next.tracking, proofs: next.proofs };
                });
                router.refresh();
              }}
            />
          ) : null}

          {offer.term_options ? (
            <section aria-labelledby="deal-terms" className="flex flex-col gap-4">
              <h2 id="deal-terms" className="text-lg font-semibold">
                Deal terms
              </h2>
              <DealTermsPanel
                terms={state.terms}
                options={offer.term_options}
                onChange={(next) => dispatch({ type: "setTerms", terms: next })}
                disabled={locked}
              />
            </section>
          ) : null}

          <section aria-labelledby="in-offer" className="flex flex-col gap-4">
            <h2 id="in-offer" className="text-lg font-semibold">
              In the offer · {inOffer.length} {inOffer.length === 1 ? "creator" : "creators"}
            </h2>
            {offer.selection_note ? <p className="text-sm text-muted-foreground">{offer.selection_note}</p> : null}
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
                      unitPriceCents={unitPriceCents(offer, state, id)}
                      packageCents={packageCents(offer, state, id)}
                      terms={terms}
                      {...cpmOf(id)}
                      {...roleOf(creatorRole(offer, id))}
                      edit={edit}
                      benchedAtRun={!c.included}
                      locked={locked}
                      onToggle={() => dispatch({ type: "toggle", id })}
                      onCpmChange={(cpmEur) => dispatch({ type: "setCpm", id, cpmEur })}
                      onCpmReset={() => dispatch({ type: "resetCpm", id })}
                      onFeeChange={(feeEur) => dispatch({ type: "setFee", id, feeEur })}
                      onFeeReset={() => dispatch({ type: "resetFee", id })}
                      onQuantity={(format, quantity) => dispatch({ type: "setQuantity", id, format, quantity })}
                    />
                  );
                })}
              </div>
            )}
          </section>

          {tier === 2 &&
            (slots.length === 0 && assets.length === 0 ? (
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
                        <Tier2SlotCard
                          key={s.id}
                          slot={s}
                          brand={offer.brand}
                          state={offer.slot_states[s.id]}
                          {...roleOf(slotRole(offer, s.id))}
                        />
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
                        <InternalAssetCard key={e.id} asset={e} {...roleOf(assetRole(offer, e.id))} />
                      ))}
                    </div>
                  </section>
                )}
                {tracks.length > 0 && (
                  <section aria-labelledby="tier2-tracks" className="flex flex-col gap-4">
                    <h2 id="tier2-tracks" className="text-lg font-semibold">
                      Catalog tracks · {tracks.length}
                    </h2>
                    <div className={GRID}>
                      {tracks.map((t) => (
                        <InternalAssetCard key={t.id} asset={t} {...roleOf(assetRole(offer, t.id))} />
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
                        {...cpmOf(id)}
                        role={creatorRole(offer, id)}
                        onAdd={() => dispatch({ type: "toggle", id })}
                        disabled={locked}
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
            totals={shown}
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
            locked={locked}
            funnel={serving && stage ? { ...serving, stage } : null}
            className="sticky bottom-0 z-10 shadow-lg lg:static lg:shadow-none"
          />
          <DealActivity events={offer.events} />
        </div>
      </div>
    </div>
  );
}
