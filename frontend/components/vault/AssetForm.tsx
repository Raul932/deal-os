"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ChipInput } from "@/components/ChipInput";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ApiError, api, unwrap } from "@/lib/api";
import { actionErrorMessage } from "@/lib/setup";
import { parsePriceInput } from "@/lib/slot-review";
import { cn } from "@/lib/utils";
import {
  KIND_LABEL,
  MAX_PRICE_EUR,
  isPriceRefusal,
  refusedPriceMessage,
  viewsLabel,
  type OwnAsset,
  type OwnAssetKind,
  type TrackCandidate,
} from "@/lib/vault";
import type { components } from "@/lib/types";
import { TrackPicker } from "./TrackPicker";

type OwnAssetCreate = components["schemas"]["OwnAssetCreate"];
type OwnAssetUpdate = components["schemas"]["OwnAssetUpdate"];

/** What the form did before it closed: saved an asset (the backend's answer) or deleted one. */
export type AssetFormResult = { type: "saved"; asset: OwnAsset } | { type: "deleted"; name: string };

const KINDS: readonly OwnAssetKind[] = ["owned_event", "music_sync"];
const PRICE_TOO_HIGH = "The price must be at most €1,000,000.";

/** The typed price in euros, or why it cannot be saved. */
function readPrice(text: string): { ok: true; valueEur: number } | { ok: false; error: string } {
  const parsed = parsePriceInput(text);
  if (!parsed.ok) return parsed;
  if (!Number.isFinite(parsed.valueEur) || parsed.valueEur > MAX_PRICE_EUR) return { ok: false, error: PRICE_TOO_HIGH };
  return parsed;
}

const sameList = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

const inputClass =
  "w-full rounded-lg border border-input bg-background px-3 text-sm outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";
const fieldLabel = "text-sm font-medium";
const hint = "text-xs text-muted-foreground";

/**
 * Add an event or a catalog track, or edit or delete one (`asset`). Create POSTs, edit PATCHes
 * only the changed fields (never the kind), delete asks first. `onClose` gets what was done,
 * or `null` when nothing was.
 */
export function AssetForm({
  open,
  asset,
  onClose,
}: {
  open: boolean;
  asset: OwnAsset | null;
  onClose(result: AssetFormResult | null): void;
}) {
  // A request in flight keeps the dialog open: the result must reach `onClose`.
  const busy = useRef(false);
  const setBusy = useCallback((value: boolean) => {
    busy.current = value;
  }, []);
  return (
    <Dialog open={open} onOpenChange={(next) => !next && !busy.current && onClose(null)}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {open && <AssetFormBody key={asset?.id ?? "new"} asset={asset} setBusy={setBusy} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function AssetFormBody({
  asset,
  setBusy,
  onClose,
}: {
  asset: OwnAsset | null;
  setBusy(value: boolean): void;
  onClose(result: AssetFormResult | null): void;
}) {
  const ids = { name: useId(), description: useId(), price: useId(), priceError: useId(), kind: useId() };
  const abort = useRef<AbortController | null>(null);
  const lock = useRef(false);
  const [kind, setKind] = useState<OwnAssetKind>(asset?.kind ?? "owned_event");
  const [name, setName] = useState(asset?.name ?? "");
  const [description, setDescription] = useState(asset?.description ?? "");
  const [priceText, setPriceText] = useState(asset ? String(asset.price_eur) : "");
  const [partners, setPartners] = useState<string[]>(asset?.partners ?? []);
  const [track, setTrack] = useState<TrackCandidate | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [priceRefusal, setPriceRefusal] = useState<string | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  // Closing the dialog stops a request still running.
  useEffect(
    () => () => {
      abort.current?.abort();
      abort.current = null;
      lock.current = false;
      setBusy(false);
      // Hidden (Activity) or closed: the aborted request never resets these itself.
      setPending(false);
      setError(null);
      setPriceRefusal(null);
      setConfirmingDelete(false);
    },
    [setBusy],
  );

  const isEvent = kind === "owned_event";
  const price = readPrice(priceText);
  const valid = name.trim() !== "" && price.ok;

  /** One request at a time; hands the result to `onClose`, or shows the backend's error. */
  async function run<T>(request: (signal: AbortSignal) => Promise<T>, done: (value: T) => AssetFormResult) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    const controller = new AbortController();
    abort.current = controller;
    setPending(true);
    setError(null);
    setPriceRefusal(null);
    try {
      const value = await request(controller.signal);
      if (controller.signal.aborted) return;
      setBusy(false);
      onClose(done(value));
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && isPriceRefusal(err)) setPriceRefusal(refusedPriceMessage(err));
      else setError(actionErrorMessage(err));
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        lock.current = false;
        setBusy(false);
        setPending(false);
      }
    }
  }

  function createBody(valueEur: number): OwnAssetCreate {
    const common = { name: name.trim(), description: description.trim(), price_eur: valueEur };
    if (isEvent) return { kind: "owned_event", ...common, partners };
    return {
      kind: "music_sync",
      ...common,
      partners: [],
      ...(track ? { content_item_id: track.content_item_id } : {}),
    };
  }

  function updateBody(current: OwnAsset, valueEur: number): OwnAssetUpdate {
    const body: OwnAssetUpdate = {};
    if (name.trim() !== current.name) body.name = name.trim();
    if (description.trim() !== current.description) body.description = description.trim();
    if (valueEur !== current.price_eur) body.price_eur = valueEur;
    if (current.kind === "owned_event" && !sameList(partners, current.partners)) body.partners = partners;
    return body;
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (!valid || !price.ok) return;
    if (!asset) {
      const body = createBody(price.valueEur);
      void run(
        (signal) => unwrap(api.POST("/api/own-assets", { body, signal })),
        (saved) => ({ type: "saved", asset: saved }),
      );
      return;
    }
    const body = updateBody(asset, price.valueEur);
    if (Object.keys(body).length === 0) {
      onClose(null);
      return;
    }
    void run(
      (signal) =>
        unwrap(api.PATCH("/api/own-assets/{asset_id}", { params: { path: { asset_id: asset.id } }, body, signal })),
      (saved) => ({ type: "saved", asset: saved }),
    );
  }

  function remove() {
    if (!asset) return;
    void run(
      (signal) => unwrap(api.DELETE("/api/own-assets/{asset_id}", { params: { path: { asset_id: asset.id } }, signal })),
      () => ({ type: "deleted", name: asset.name }),
    );
  }

  function pickTrack(c: TrackCandidate | null) {
    setTrack(c);
    if (c) setName(c.title);
  }

  const localPriceError = priceText.trim() !== "" && !price.ok ? price.error : null;
  const priceError = localPriceError ?? priceRefusal;
  const showPriceError = priceError !== null;
  const dealCount = asset?.deals.length ?? 0;
  const dealsPhrase = dealCount === 0 ? "It is in no deal yet." : `It is in ${dealCount === 1 ? "1 deal" : `${dealCount} deals`}: they keep it.`;

  return (
    <form onSubmit={save} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle>{asset ? `Edit ${asset.name}` : "Add an asset"}</DialogTitle>
        <DialogDescription>
          {isEvent
            ? "An event the group runs. Several brands can buy it."
            : "A catalog track for sync. Several brands can buy it."}
        </DialogDescription>
      </DialogHeader>

      <div className="flex flex-col gap-1.5">
        <span id={ids.kind} className={fieldLabel}>
          Kind
        </span>
        {asset ? (
          <p className="text-sm text-muted-foreground">{KIND_LABEL[asset.kind]}</p>
        ) : (
          <div role="group" aria-labelledby={ids.kind} className="inline-flex self-start overflow-hidden rounded-lg border border-input">
            {KINDS.map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={kind === k}
                disabled={pending}
                onClick={() => {
                  setKind(k);
                  setError(null);
                }}
                className={cn(
                  "inline-flex min-h-9 items-center px-3 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                  kind === k ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {KIND_LABEL[k]}
              </button>
            ))}
          </div>
        )}
      </div>

      {!isEvent && !asset && (
        <div className="flex flex-col gap-1.5">
          <span className={fieldLabel}>Pick from the label&apos;s indexed videos</span>
          <TrackPicker value={track?.content_item_id ?? null} onPick={pickTrack} disabled={pending} />
          <p className={hint}>Or type a name by hand for a track that is not indexed.</p>
        </div>
      )}
      {!isEvent && asset && (asset.artist || asset.views != null) && (
        <p className="text-sm text-muted-foreground">
          {[asset.artist, asset.views != null ? `${viewsLabel(asset.views)} on YouTube` : null].filter(Boolean).join(" · ")}
        </p>
      )}

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.name} className={fieldLabel}>
          Name
        </label>
        <input
          id={ids.name}
          value={name}
          autoComplete="off"
          disabled={pending}
          onChange={(e) => setName(e.target.value)}
          placeholder={isEvent ? "For example: Beach, Please!" : "Artist - Title"}
          className={cn(inputClass, "h-10")}
        />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.description} className={fieldLabel}>
          What the brand gets
        </label>
        <textarea
          id={ids.description}
          value={description}
          rows={2}
          disabled={pending}
          onChange={(e) => setDescription(e.target.value)}
          placeholder={
            isEvent
              ? "For example: stage branding and sampling at the festival"
              : "For example: sync of the track in a scene or a campaign"
          }
          className={cn(inputClass, "resize-y py-2")}
        />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor={ids.price} className={fieldLabel}>
          Price
        </label>
        <div className="relative self-start">
          <span aria-hidden className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-sm text-muted-foreground">
            €
          </span>
          <input
            id={ids.price}
            inputMode="decimal"
            autoComplete="off"
            value={priceText}
            disabled={pending}
            onChange={(e) => {
              setPriceText(e.target.value);
              setPriceRefusal(null);
            }}
            aria-invalid={showPriceError || undefined}
            aria-describedby={showPriceError ? ids.priceError : undefined}
            className={cn(inputClass, "h-10 w-40 pl-7 tabular-nums", showPriceError && "border-destructive")}
          />
        </div>
        {priceError && (
          <p id={ids.priceError} className="text-sm text-destructive">
            {priceError}
          </p>
        )}
      </div>

      {isEvent && (
        <div className="flex flex-col gap-1">
          <ChipInput
            label="Partner brands"
            values={partners}
            onChange={setPartners}
            placeholder="Add a brand and press Enter"
            disabled={pending}
          />
          <p className={hint}>A competitor of a partner is never offered this event.</p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {confirmingDelete && asset ? (
        <div className="flex flex-col gap-3 rounded-lg border border-destructive/40 bg-destructive/5 p-3">
          <p className="text-sm font-medium">{`Delete ${asset.name}? ${dealsPhrase} It will no longer be offered or shown under the scenes it fits.`}</p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => setConfirmingDelete(false)}
              className="min-h-10 px-4"
            >
              Keep it
            </Button>
            <Button type="button" variant="destructive" disabled={pending} onClick={remove} className="min-h-10 px-4">
              {pending ? "Deleting…" : "Delete"}
            </Button>
          </div>
        </div>
      ) : (
        <DialogFooter className="sm:justify-between">
          {asset ? (
            <Button
              type="button"
              variant="ghost"
              disabled={pending}
              onClick={() => {
                setError(null);
                setConfirmingDelete(true);
              }}
              className="min-h-10 px-3 text-destructive hover:text-destructive"
            >
              Delete asset
            </Button>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={pending} onClick={() => onClose(null)} className="min-h-10 px-4">
              Cancel
            </Button>
            <Button type="submit" disabled={!valid || pending} className="min-h-10 px-4">
              {pending ? "Saving…" : "Save asset"}
            </Button>
          </div>
        </DialogFooter>
      )}
    </form>
  );
}
