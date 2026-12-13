"use client";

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
import type { CreatorUpdate } from "@/lib/creator-pricing";
import { actionErrorMessage, type CreatorSummary, type Entity } from "@/lib/setup";
import { cn } from "@/lib/utils";

const NO_AGENCY = "none";

const FIELD =
  "h-11 w-full rounded-lg border border-border bg-card px-3 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none";

export const HANDLES_NOTE =
  "YouTube, TikTok and Instagram handles can't be changed here: the posts, metrics and ledger belong to the account. To use another account, add the creator again in Setup.";

interface DetailsDraft {
  name: string;
  agency: string; // an entity id, or NO_AGENCY
  isRoster: boolean;
}

function draftOf(c: CreatorSummary): DetailsDraft {
  return {
    name: c.name,
    agency: c.entity_id == null ? NO_AGENCY : String(c.entity_id),
    isRoster: c.is_roster,
  };
}

/** Only the fields that differ from the creator: the `PATCH` leaves the rest as stored. */
export function detailsBody(c: CreatorSummary, d: DetailsDraft): CreatorUpdate {
  const body: CreatorUpdate = {};
  const name = d.name.trim();
  if (name !== c.name) body.name = name;
  const entityId = d.agency === NO_AGENCY ? null : Number(d.agency);
  if (entityId !== (c.entity_id ?? null)) body.entity_id = entityId;
  if (d.isRoster !== c.is_roster) body.is_roster = d.isRoster;
  return body;
}

/**
 * The creator's name, agency and list, behind an "Edit details" button. The handles stay
 * fixed: the indexed posts and the ledger belong to the account.
 */
export function CreatorDetailsDialog({
  creator,
  entities,
  onSaved,
}: {
  creator: CreatorSummary;
  entities: Entity[];
  onSaved?(creator: CreatorSummary): void;
}) {
  const router = useRouter();
  const ids = { name: useId(), agency: useId(), list: useId() };
  const lock = useRef(false);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<DetailsDraft>(() => draftOf(creator));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The creator's agency stays listed even when the entities could not be loaded.
  const options =
    creator.entity_id != null && !entities.some((e) => e.id === creator.entity_id)
      ? [...entities, { id: creator.entity_id, name: creator.entity_name ?? "Current agency", kind: "agency" as const }]
      : entities;

  const body = detailsBody(creator, draft);
  const blank = draft.name.trim() === "";
  const changed = Object.keys(body).length > 0;

  function onOpenChange(next: boolean) {
    if (pending) return;
    if (next) {
      setDraft(draftOf(creator));
      setError(null);
    }
    setOpen(next);
  }

  function edit(change: Partial<DetailsDraft>) {
    setDraft((d) => ({ ...d, ...change }));
    setError(null);
  }

  async function save() {
    if (lock.current || blank || !changed) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      const updated = await unwrap(
        api.PATCH("/api/creators/{creator_id}", {
          params: { path: { creator_id: creator.id } },
          body,
        }),
      );
      setOpen(false);
      onSaved?.(updated);
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <>
      <Button type="button" variant="outline" className="min-h-11 px-4" onClick={() => onOpenChange(true)}>
        Edit details
      </Button>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Edit details</DialogTitle>
            <DialogDescription>{creator.name}&apos;s name, agency and list.</DialogDescription>
          </DialogHeader>
          <form
            className="flex flex-col gap-4"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <div className="flex flex-col gap-2">
              <label htmlFor={ids.name} className="text-sm font-medium">
                Name
              </label>
              <input
                id={ids.name}
                type="text"
                required
                autoComplete="off"
                value={draft.name}
                aria-invalid={blank ? true : undefined}
                onChange={(e) => edit({ name: e.target.value })}
                className={FIELD}
              />
            </div>
            <div className="flex flex-col gap-2">
              <label htmlFor={ids.agency} className="text-sm font-medium">
                Agency
              </label>
              <select
                id={ids.agency}
                value={draft.agency}
                onChange={(e) => edit({ agency: e.target.value })}
                className={FIELD}
              >
                {options.map((e) => (
                  <option key={e.id} value={String(e.id)}>
                    {e.name}
                  </option>
                ))}
                <option value={NO_AGENCY}>No agency</option>
              </select>
            </div>
            <div className="flex flex-col gap-2">
              <span id={ids.list} className="text-sm font-medium">
                List
              </span>
              <div role="group" aria-labelledby={ids.list} className="flex w-fit rounded-lg border border-border bg-card p-1">
                {(
                  [
                    [true, "Roster"],
                    [false, "Market creator"],
                  ] as const
                ).map(([isRoster, label]) => (
                  <button
                    key={label}
                    type="button"
                    aria-pressed={draft.isRoster === isRoster}
                    onClick={() => edit({ isRoster })}
                    className={cn(
                      "min-h-11 rounded-md px-4 text-sm font-medium",
                      draft.isRoster === isRoster ? "bg-primary text-primary-foreground" : "text-muted-foreground",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <p className="text-sm text-muted-foreground">{HANDLES_NOTE}</p>
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <DialogFooter>
              <DialogClose render={<Button variant="outline" className="min-h-11 px-4" disabled={pending} />}>
                Cancel
              </DialogClose>
              <Button type="submit" className="min-h-11 px-4" disabled={blank || !changed || pending}>
                {pending ? "Saving…" : "Save details"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
