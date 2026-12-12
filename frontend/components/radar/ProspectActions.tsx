"use client";

import { Star, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState } from "react";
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

/** Shortlist (with an optional note) and Dismiss for one prospect; both reload the list. */
export function ProspectActions({
  id,
  name,
  shortlisted,
}: {
  id: number;
  name: string;
  shortlisted: boolean;
}) {
  const router = useRouter();
  const noteId = useId();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  // A ref as well as state: a double click must not send twice before the re-render.
  const pendingRef = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const path = { params: { path: { prospect_id: id } } };

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    if (pendingRef.current) return false;
    pendingRef.current = true;
    setPending(true);
    setError(null);
    try {
      await action();
      router.refresh();
      return true;
    } catch (e) {
      setError(briefErrorMessage(e));
      return false;
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }

  async function shortlist() {
    const body = { note: note.trim() || null };
    const done = await run(() =>
      unwrap(api.POST("/api/radar/future-stars/prospects/{prospect_id}/shortlist", { ...path, body })),
    );
    if (done) setOpen(false);
  }

  function dismiss() {
    void run(() => unwrap(api.POST("/api/radar/future-stars/prospects/{prospect_id}/dismiss", path)));
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {!shortlisted && (
          <Button
            type="button"
            className="min-h-11 gap-2 px-4"
            disabled={pending}
            aria-label={`Shortlist ${name}`}
            onClick={() => setOpen(true)}
          >
            <Star aria-hidden className="size-4" />
            Shortlist
          </Button>
        )}
        <Button
          type="button"
          variant="outline"
          className="min-h-11 gap-2 px-4"
          disabled={pending}
          aria-label={`Dismiss ${name}`}
          onClick={dismiss}
        >
          <X aria-hidden className="size-4" />
          Dismiss
        </Button>
      </div>
      {error && !open && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <Dialog open={open} onOpenChange={(next) => !pending && setOpen(next)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{`Shortlist ${name}?`}</DialogTitle>
            <DialogDescription>
              Shortlisted creators are the ones to contact first. Add a note for the team if you like.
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
            rows={3}
            placeholder="Why them, who calls, when…"
            className="w-full resize-y rounded-xl border border-input bg-transparent px-4 py-3 text-sm leading-relaxed placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50"
          />
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
              Cancel
            </DialogClose>
            <Button type="button" className="min-h-11 px-4" disabled={pending} onClick={shortlist}>
              Save to shortlist
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
