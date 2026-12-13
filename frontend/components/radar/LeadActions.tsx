"use client";

import { BadgeCheck, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, useTransition } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";

/**
 * Confirm (with an optional note) and Dismiss for one unconfirmed lead (#161). Both act on
 * every item of the lead, a story series' stories included, and reload the feed. A confirmed
 * lead is in the ledger as paid ads by the rep; the next scan makes it a campaign.
 */
export function LeadActions({ brand, ids }: { brand: string; ids: number[] }) {
  const router = useRouter();
  const noteId = useId();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  // A ref as well as state: a double click must not send twice before the re-render.
  const pendingRef = useRef(false);
  const [acting, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dismissOpen, setDismissOpen] = useState(false);
  // The refresh runs in a transition, and a finished action keeps the buttons off until the
  // lead's ids change or the card goes: a second click must not post ids that are gone.
  const [refreshing, startTransition] = useTransition();
  const idsKey = ids.join(",");
  const [doneFor, setDoneFor] = useState<string | null>(null);
  const finished = doneFor === idsKey;
  const pending = acting || refreshing || finished;
  const items = ids.length === 1 ? "1 item" : `${ids.length} items`;

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    if (pendingRef.current) return false;
    pendingRef.current = true;
    setPending(true);
    setError(null);
    try {
      await action();
      setDoneFor(idsKey);
      startTransition(() => router.refresh());
      return true;
    } catch (e) {
      setError(briefErrorMessage(e));
      return false;
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }

  async function confirm() {
    const body = { content_item_ids: ids, note: note.trim() || null };
    const done = await run(() => unwrap(api.POST("/api/radar/leads/confirm", { body })));
    if (done) setOpen(false);
  }

  async function dismiss() {
    const done = await run(() =>
      unwrap(api.POST("/api/radar/leads/dismiss", { body: { content_item_ids: ids } })),
    );
    if (done) setDismissOpen(false);
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          className="min-h-11 gap-2 px-4"
          disabled={pending}
          aria-label={`Confirm ${brand} as paid`}
          onClick={() => setOpen(true)}
        >
          <BadgeCheck aria-hidden className="size-4" />
          Confirm as paid
        </Button>
        <Button
          type="button"
          variant="outline"
          className="min-h-11 gap-2 px-4"
          disabled={pending}
          aria-label={`Dismiss ${brand}`}
          onClick={() => setDismissOpen(true)}
        >
          <X aria-hidden className="size-4" />
          Dismiss
        </Button>
      </div>
      {error && !open && !dismissOpen && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Dialog open={dismissOpen} onOpenChange={(next) => !pending && setDismissOpen(next)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{`Dismiss ${brand}?`}</DialogTitle>
            <DialogDescription>Dismiss this lead? It won&apos;t show again.</DialogDescription>
          </DialogHeader>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
              Cancel
            </DialogClose>
            <Button type="button" className="min-h-11 px-4" disabled={pending} onClick={dismiss}>
              Dismiss lead
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={open} onOpenChange={(next) => !pending && setOpen(next)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{`Confirm ${brand} as paid?`}</DialogTitle>
            <DialogDescription>
              {`Adds ${items} to the ledger as paid ads by ${brand}. The next scan groups them into a campaign.`}
            </DialogDescription>
          </DialogHeader>
          <label htmlFor={noteId} className="text-sm font-medium">
            Note (optional)
          </label>
          <textarea
            id={noteId}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            disabled={pending}
            maxLength={500}
            rows={3}
            placeholder="What shows it is paid: a link sticker, a code, a brand repost…"
            className="w-full resize-y rounded-xl border border-input bg-transparent px-4 py-3 text-sm leading-relaxed placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50"
          />
          {error && open && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
              Cancel
            </DialogClose>
            <Button type="button" className="min-h-11 px-4" disabled={pending} onClick={confirm}>
              Confirm as paid
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
