"use client";

import { Ban, Heart } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { StatusPill } from "@/components/deals/StatusPill";
import { EvidenceButton } from "@/components/EvidenceButton";
import { PreviewPanel } from "@/components/PreviewPanel";
import { BeforeAfter } from "@/components/production/BeforeAfter";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ApiError, api, unwrap } from "@/lib/api";
import { categoryLabel } from "@/lib/creator-pricing";
import { toCents } from "@/lib/pricing";
import { formatEurWhole, LEVEL_LABEL } from "@/lib/production";
import { actionErrorMessage } from "@/lib/setup";
import { parsePriceInput } from "@/lib/slot-review";
import { cn } from "@/lib/utils";
import { PRICE_BOUNDS, PRODUCTION_TYPE_LABEL, dealRoomHref, dealsHeading, localToday, refusedPriceMessage, slotState, startOfferBlock, type DealRef, type VaultSlot } from "@/lib/vault";
import { SafetyFlag, StatePill } from "./VaultSlots";

const MAX_PRICE_EUR = 1_000_000;
const label = "mb-2 text-xs font-medium text-muted-foreground";
const textLink =
  "inline-flex items-center text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring";

/** Ten marks, the first `score` lit: the fit at a glance. */
function FitMarks({ score }: { score: number }) {
  return (
    <span aria-hidden className="flex gap-0.5">
      {Array.from({ length: 10 }, (_, i) => (
        <span key={i} className={cn("h-1.5 w-2 rounded-sm", i < score ? "bg-primary" : "bg-muted")} />
      ))}
    </span>
  );
}

function DealLine({
  deal,
  busy,
  onRelease,
}: {
  deal: DealRef;
  busy: boolean;
  onRelease(): void;
}) {
  return (
    <li className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-t border-border px-3 py-2.5 text-sm">
      <span className="font-semibold">{deal.brand}</span>
      <Link href={`/offers/${deal.offer_id}`} className={textLink}>
        {`Deal #${deal.offer_id}`}
      </Link>
      <StatusPill status={deal.status} />
      {deal.released && <span className="text-xs text-muted-foreground">Released</span>}
      {deal.hold !== "none" && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={onRelease}
          aria-label={`Release the slot from ${deal.brand}, deal #${deal.offer_id}`}
          className="ml-auto min-h-8 px-3"
        >
          Release
        </Button>
      )}
    </li>
  );
}

/**
 * "Start an offer with it" (#142): the Deal Room brief for the brand picked here (the slot's
 * brands, as the concept preview lists them) and the slot's category. A slot Tier 2 cannot take is closed:
 * the button stays, disabled.
 */
function StartOffer({
  category,
  brands,
  blocked,
}: {
  category: string;
  brands: readonly string[];
  /** Why an offer cannot include this slot (`startOfferBlock`), or null. */
  blocked: string | null;
}) {
  const reasonId = useId();
  const [picked, setPicked] = useState("");
  // A refresh can bring a new brand list: a choice no longer in it falls back to the first.
  const brand = brands.includes(picked) ? picked : (brands[0] ?? "");
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      {brands.length > 0 && (
        <select
          aria-label="Brand for the offer"
          value={brand}
          disabled={blocked !== null}
          onChange={(e) => setPicked(e.target.value)}
          className="h-9 min-w-0 max-w-full rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        >
          {brands.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
        </select>
      )}
      {blocked !== null ? (
        <Button type="button" disabled aria-describedby={reasonId} className="min-h-9 px-3">
          Start an offer with it
        </Button>
      ) : (
        <Link href={dealRoomHref(brand, category)} className={buttonVariants({ className: "min-h-9 px-3" })}>
          Start an offer with it
        </Link>
      )}
      {blocked !== null && (
        <p id={reasonId} className="w-full text-sm text-muted-foreground">
          {blocked}
        </p>
      )}
    </div>
  );
}

/**
 * The chosen slot: where it is being sold, why it is worth its price, its concept preview, and
 * what can be done with it. Release, Change price and Take out call the backend, then refresh
 * the page's data.
 */
export function VaultSlotPanel({
  slot,
  brands = [],
  onTakenOut,
}: {
  slot: VaultSlot;
  /** The brands the concept preview offers (`previewBrands`). */
  brands?: readonly string[];
  /** Called with the confirmation after a take-out: the slot leaves the Vault, and this panel. */
  onTakenOut?(message: string): void;
}) {
  const router = useRouter();
  const headingId = useId();
  const priceId = useId();
  const lock = useRef(false);
  const abort = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [priceText, setPriceText] = useState("");
  const [priceError, setPriceError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  const state = slotState(slot);
  const available = state === "published";
  const level = slot.integration_level ? LEVEL_LABEL[slot.integration_level] : null;
  const reserving = slot.deals.filter((d) => d.hold === "reserved").length;
  const path = { params: { path: { slot_id: slot.id } } };

  // Leaving the page (or hiding it in Activity) stops the request and drops transient state.
  useEffect(
    () => () => {
      abort.current?.abort();
      abort.current = null;
      lock.current = false;
      setPending(false);
      setNotice(null);
      setError(null);
      setPriceError(null);
      setEditing(false);
      setConfirming(false);
    },
    [],
  );

  /**
   * One request at a time; true when the backend accepted it. `onRefused` may take a refused
   * request (it returns true once it has shown the reason itself).
   */
  async function run(
    request: (signal: AbortSignal) => Promise<unknown>,
    done: string,
    onRefused?: (err: unknown) => boolean,
  ): Promise<boolean> {
    if (lock.current) return false;
    lock.current = true;
    const controller = new AbortController();
    abort.current = controller;
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      await request(controller.signal);
      if (controller.signal.aborted) return false;
      setNotice(done);
      router.refresh();
      return true;
    } catch (err) {
      if (controller.signal.aborted) return false;
      if (!onRefused?.(err)) setError(actionErrorMessage(err));
      return false;
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        lock.current = false;
        setPending(false);
      }
    }
  }

  function release(deal: DealRef) {
    void run(
      (signal) =>
        unwrap(
          api.POST("/api/vault/slots/{slot_id}/release", { ...path, body: { offer_id: deal.offer_id }, signal }),
        ),
      `Released. Deal #${deal.offer_id} keeps its status.`,
    );
  }

  function startEditing() {
    setPriceText(String(slot.value_eur));
    setPriceError(null);
    setEditing(true);
  }

  async function savePrice(event: FormEvent) {
    event.preventDefault();
    const parsed = parsePriceInput(priceText);
    if (!parsed.ok) {
      setPriceError(parsed.error);
      return;
    }
    if (!Number.isFinite(parsed.valueEur) || parsed.valueEur > MAX_PRICE_EUR) {
      setPriceError(PRICE_BOUNDS);
      return;
    }
    setPriceError(null);
    const saved = await run(
      (signal) =>
        unwrap(api.PATCH("/api/vault/slots/{slot_id}", { ...path, body: { value_eur: parsed.valueEur }, signal })),
      "Price saved. Saved deals keep the price they were built with.",
      (err) => {
        if (!(err instanceof ApiError) || err.status !== 422) return false;
        setPriceError(refusedPriceMessage(err));
        return true;
      },
    );
    if (saved) setEditing(false);
  }

  async function takeOut() {
    const message = `Taken out. The slot is Approved again in ${slot.production_title}.`;
    const done = await run(
      (signal) => unwrap(api.PATCH("/api/vault/slots/{slot_id}", { ...path, body: { published: false }, signal })),
      message,
    );
    setConfirming(false);
    if (done) onTakenOut?.(message);
  }

  return (
    <section
      aria-labelledby={headingId}
      className="flex min-w-0 flex-col gap-5 rounded-xl border border-border bg-card p-4"
    >
      <header className="flex flex-col gap-1">
        <div className="flex items-start gap-2">
          <h2 id={headingId} className="font-semibold">
            {categoryLabel(slot.category)}
            {level && <span className="font-normal text-muted-foreground">{` · ${level}`}</span>}
          </h2>
          <span className="ml-auto">
            <StatePill state={state} />
          </span>
        </div>
        <p className="text-sm text-muted-foreground">
          {`${slot.production_title} · Scene ${slot.scene_number} · ${slot.scene_heading}`}
        </p>
        <SafetyFlag slot={slot} detail />
      </header>

      {editing ? (
        <form onSubmit={savePrice} className="flex flex-col gap-1.5">
          <label htmlFor={priceId} className="text-sm font-medium">
            New price
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <span aria-hidden className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-sm text-muted-foreground">
                €
              </span>
              <input
                id={priceId}
                inputMode="decimal"
                autoComplete="off"
                value={priceText}
                onChange={(e) => setPriceText(e.target.value)}
                aria-invalid={priceError ? true : undefined}
                className="h-9 w-32 rounded-lg border border-input bg-background pr-3 pl-7 text-sm tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
            </div>
            <Button type="submit" disabled={pending} className="min-h-9 px-3">
              {pending ? "Saving…" : "Save"}
            </Button>
            <Button type="button" variant="outline" disabled={pending} onClick={() => setEditing(false)} className="min-h-9 px-3">
              Cancel
            </Button>
          </div>
          {priceError && <p className="text-sm text-destructive">{priceError}</p>}
        </form>
      ) : (
        <p className="flex flex-wrap items-baseline gap-x-2.5">
          <span className="text-2xl font-semibold tracking-tight tabular-nums">
            {formatEurWhole(toCents(slot.value_eur))}
          </span>
          <span className="text-sm text-muted-foreground">
            {[PRODUCTION_TYPE_LABEL[slot.production_type], level && `${level} placement`].filter(Boolean).join(" · ")}
          </span>
        </p>
      )}

      <div>
        <h3 className={label}>Where it is being sold</h3>
        <div className="overflow-hidden rounded-lg border border-border">
          <p className="bg-muted/50 px-3 py-2 text-sm font-semibold">{dealsHeading(slot)}</p>
          {slot.deals.length > 0 && (
            <ul aria-label="Deals that list this slot">
              {slot.deals.map((deal) => (
                <DealLine key={deal.offer_id} deal={deal} busy={pending} onRelease={() => release(deal)} />
              ))}
            </ul>
          )}
        </div>
        {reserving > 1 && (
          <p className="mt-1.5 text-xs text-muted-foreground">The first deal marked Won gets the slot.</p>
        )}
      </div>

      <div>
        <h3 className={label}>Why it is worth it</h3>
        <div className="flex flex-col gap-3 text-sm">
          {slot.fit_score != null && (
            <p className="flex items-center gap-2 font-semibold">
              <span className="tabular-nums">{`Fit ${slot.fit_score}/10`}</span>
              <FitMarks score={slot.fit_score} />
            </p>
          )}
          {slot.fit_reason && <p>{slot.fit_reason}</p>}
          {slot.source_lines.length > 0 && (
            <blockquote aria-label="Script lines" className="border-l-2 border-input pl-3 italic text-muted-foreground">
              {slot.source_lines.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            </blockquote>
          )}
          {slot.suggested_brands.length > 0 && (
            <ul aria-label="Suggested brands" className="flex flex-wrap gap-1.5">
              {slot.suggested_brands.map((b) => (
                <li
                  key={b.brand}
                  title={b.reason}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-0.5 text-xs"
                >
                  {b.brand}
                  {b.is_affinity && (
                    <span className="inline-flex items-center gap-1 text-severity-clean">
                      <Heart aria-hidden className="size-3" />
                      Affinity
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {slot.blocked_brands.map((b) => (
            <div
              key={b.brand}
              className="flex flex-col gap-2 rounded-lg border border-severity-hard/50 bg-severity-hard/10 p-3"
            >
              <div className="flex items-start gap-2">
                <Ban aria-hidden className="mt-0.5 size-4 shrink-0 text-severity-hard" />
                <div>
                  <p className="font-medium">{`Blocked: ${b.brand}`}</p>
                  <p className="text-muted-foreground">{b.reason}</p>
                </div>
              </div>
              {b.exposure && <EvidenceButton exposure={b.exposure} label="Blocked brand" />}
            </div>
          ))}
          {slot.rewrite && <BeforeAfter rewrite={slot.rewrite} stacked />}
        </div>
      </div>

      <PreviewPanel slot={slot} brands={brands} />

      <div>
        <h3 className={label}>Actions</h3>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={!available || pending || editing}
            onClick={startEditing}
            className="min-h-9 px-3"
          >
            Change price
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={!available || pending}
            onClick={() => {
              setError(null);
              setConfirming(true);
            }}
            className="min-h-9 px-3"
          >
            Take out of the Vault
          </Button>
        </div>
        {!available && (
          <p className="mt-1.5 text-xs text-muted-foreground">
            {state === "sold" ? "A sold slot is closed." : "Release it first to change its price or take it out."}
          </p>
        )}
        <StartOffer category={slot.category} brands={brands} blocked={startOfferBlock(slot, localToday())} />
        <Link href={`/script-to-sponsors/${slot.production_id}`} className={cn(textLink, "mt-2 min-h-9")}>
          Open in Script-to-Sponsors
        </Link>
      </div>

      {notice && (
        <p role="status" className="text-sm text-severity-clean">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      <Dialog open={confirming} onOpenChange={(open) => !pending && setConfirming(open)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Take this slot out of the Vault?</DialogTitle>
            <DialogDescription>{`It goes back to Approved in ${slot.production_title}.`}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
              Cancel
            </DialogClose>
            <Button type="button" onClick={() => void takeOut()} disabled={pending} className="min-h-11 px-4">
              {pending ? "Taking out…" : "Take out"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
