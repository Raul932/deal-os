"use client";

import { Archive } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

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
import { actionErrorMessage } from "@/lib/setup";
import { slotNoun } from "@/lib/slot-review";
import { useSlotRequests } from "./SlotRequests";

/**
 * Publishes the production's approved slots to the Inventory Vault after a confirmation.
 * The count shown is the backend's `published_slot_ids`, not the approved count sent in.
 */
export function PublishToVault({ productionId, approved }: { productionId: number; approved: number }) {
  const router = useRouter();
  const { busy: slotsSaving } = useSlotRequests();
  const lock = useRef(false);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [published, setPublished] = useState<number | null>(null);

  async function publish() {
    if (lock.current || slotsSaving) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      const result = await unwrap(
        api.POST("/api/productions/{production_id}/publish", {
          params: { path: { production_id: productionId } },
        }),
      );
      setPublished(result.published_slot_ids.length);
      setOpen(false);
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  function onOpenChange(next: boolean) {
    if (pending) return;
    setOpen(next);
    if (next) {
      setError(null);
      setPublished(null);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button type="button" disabled={approved === 0 || slotsSaving} onClick={() => onOpenChange(true)} className="min-h-11 px-4">
        <Archive aria-hidden />
        Publish to Vault
      </Button>
      {approved === 0 && published === null && <p className="text-sm text-muted-foreground">Approve a slot to publish it</p>}
      {published !== null && (
        <p role="status" className="flex flex-wrap items-center gap-x-2 text-sm">
          {published === 0 ? "Nothing new to publish" : `Published ${published} ${slotNoun(published)}`}
          {published > 0 && (
            <Link
              href="/vault"
              className="inline-flex min-h-11 items-center font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              View in the Vault
            </Link>
          )}
        </p>
      )}

      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Publish to the Vault?</DialogTitle>
            <DialogDescription>
              {`Publish ${approved} approved ${slotNoun(approved)} to the Inventory Vault.`}
            </DialogDescription>
          </DialogHeader>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {slotsSaving && <p className="text-sm text-muted-foreground">Saving your slot changes…</p>}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
              Cancel
            </DialogClose>
            <Button type="button" onClick={publish} disabled={pending || slotsSaving} className="min-h-11 px-4">
              {pending ? "Publishing…" : "Publish"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
