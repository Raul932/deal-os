"use client";

import { Check, Pencil, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, useTransition, type FormEvent, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { STATUS_LABEL, type Slot } from "@/lib/production";
import { actionErrorMessage } from "@/lib/setup";
import { canReview, parsePriceInput } from "@/lib/slot-review";
import { useReportSlotBusy, useSlotRequests } from "./SlotRequests";

type Decision = "approved" | "rejected";
type SlotPatch = { status: Decision } | { value_eur: number };

/**
 * Approve, reject and re-price one slot. The status switches at once and rolls back on failure;
 * on success the page re-reads the production, so the Budget Recovery Bar shows the backend's sum.
 * Slots already in the Vault show their status only.
 */
export function SlotActions({ slot }: { slot: Slot }) {
  const router = useRouter();
  const { locked } = useSlotRequests();
  const lock = useRef(false);
  const [status, setStatus] = useState<Slot["status"]>(slot.status);
  const [pending, setPending] = useState(false);
  const [refreshing, startRefresh] = useTransition();
  const [seenStatus, setSeenStatus] = useState(slot.status);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [priceText, setPriceText] = useState("");
  const errorId = useId();
  const editButton = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);

  // The Edit price button is gone while the editor is open: give it focus back once it returns.
  useEffect(() => {
    if (!editing && returnFocus.current) {
      returnFocus.current = false;
      editButton.current?.focus();
    }
  }, [editing]);

  // Publish waits until the save and the refresh that follows it are both done.
  useReportSlotBusy(slot.id, pending || refreshing);

  // The key is the slot id, so a refresh keeps this component: take the saved status from the
  // props unless a request of ours is still in flight.
  if (slot.status !== seenStatus) {
    setSeenStatus(slot.status);
    if (!pending) setStatus(slot.status);
  }

  if (!canReview(slot.status)) {
    return <p className="text-sm font-medium text-muted-foreground">{STATUS_LABEL[slot.status]}</p>;
  }

  async function send(body: SlotPatch, rollback: Slot["status"]): Promise<boolean> {
    if (lock.current) return false;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      await unwrap(api.PATCH("/api/slots/{slot_id}", { params: { path: { slot_id: slot.id } }, body }));
      startRefresh(() => router.refresh());
      return true;
    } catch (err) {
      setStatus(rollback);
      setError(actionErrorMessage(err));
      return false;
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  function decide(decision: Decision) {
    if (lock.current || status === decision) return;
    const before = status;
    setStatus(decision);
    void send({ status: decision }, before);
  }

  function openEditor() {
    setError(null);
    setPriceText(String(slot.value_eur));
    setEditing(true);
  }

  function closeEditor() {
    returnFocus.current = true;
    setEditing(false);
    setError(null);
  }

  async function savePrice(event?: FormEvent) {
    event?.preventDefault();
    const parsed = parsePriceInput(priceText);
    if (!parsed.ok) {
      setError(parsed.error);
      return;
    }
    if (await send({ value_eur: parsed.valueEur }, status)) closeEditor();
  }

  function onPriceKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape" && !pending) closeEditor();
  }

  const toggle = (decision: Decision, label: string, Icon: typeof Check) => (
    <Button
      type="button"
      variant={status === decision ? "default" : "outline"}
      aria-pressed={status === decision}
      disabled={pending || locked}
      onClick={() => decide(decision)}
      className="min-h-11 px-4"
    >
      <Icon aria-hidden />
      {label}
    </Button>
  );

  return (
    <div className="flex flex-col gap-3 border-t border-border pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Review" className="flex gap-2">
          {toggle("approved", "Approve", Check)}
          {toggle("rejected", "Reject", X)}
        </div>
        {!editing && (
          <Button
            ref={editButton}
            type="button"
            variant="ghost"
            disabled={pending || locked}
            onClick={openEditor} className="min-h-11 px-4">
            <Pencil aria-hidden />
            Edit price
          </Button>
        )}
      </div>

      {editing && (
        <form onSubmit={savePrice} className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-sm font-medium">
            Price in euros
            <input
              type="text"
              inputMode="decimal"
              autoFocus
              value={priceText}
              onChange={(e) => setPriceText(e.target.value)}
              onKeyDown={onPriceKey}
              aria-invalid={error !== null}
              aria-describedby={error ? errorId : undefined}
              className="min-h-11 w-36 rounded-lg border border-input bg-background px-3 tabular-nums outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive"
            />
          </label>
          <Button type="submit" disabled={pending || locked} className="min-h-11 px-4">
            Save
          </Button>
          <Button
            type="button"
            variant="ghost"
            disabled={pending || locked}
            onClick={closeEditor}
            className="min-h-11 px-4"
          >
            Cancel
          </Button>
        </form>
      )}

      {error && (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
