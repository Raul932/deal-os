"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { CreatorDetailsDialog } from "@/components/CreatorDetailsDialog";
import { CreatorPricingEditor } from "@/components/CreatorPricingEditor";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, unwrap } from "@/lib/api";
import { pricingSummary } from "@/lib/creator-pricing";
import type { CreatorProfile } from "@/lib/creators";
import { actionErrorMessage, type CreatorSummary, type Entity } from "@/lib/setup";
import { useCreatorPolling } from "@/lib/use-creator-polling";
import { AddCreatorForm } from "./AddCreatorForm";
import { CsvImport } from "./CsvImport";
import { CreatorStatus } from "./CreatorStatus";
import { ROW, SetupSection } from "./SetupSection";

function owner(c: CreatorSummary): string {
  if (!c.is_roster) return "Market creator";
  return c.entity_name ? `Roster · ${c.entity_name}` : "Roster";
}

/** The Setup creator list: the rows the backend holds, with their index status. */
export function SetupCreators({ initial, entities }: { initial: CreatorSummary[]; entities: Entity[] }) {
  const [rows, setRows] = useState(initial);
  // New rows from the server (after a refresh) replace the local ones.
  const [seen, setSeen] = useState(initial);
  if (seen !== initial) {
    setSeen(initial);
    setRows(initial);
  }
  const router = useRouter();
  const { unreachable, stalled, resume, markLocalChange } = useCreatorPolling(rows, setRows, { onSettled: () => router.refresh() });
  const [retrying, setRetrying] = useState<ReadonlySet<number>>(new Set());
  const [retryErrors, setRetryErrors] = useState<Record<number, string>>({});
  const inFlight = useRef(new Set<number>());

  async function retry(id: number) {
    if (inFlight.current.has(id)) return;
    inFlight.current.add(id);
    setRetrying(new Set(inFlight.current));
    // A poll already in flight must not undo the reindex answer.
    markLocalChange();
    setRetryErrors((current) => {
      const next = { ...current };
      delete next[id];
      return next;
    });
    try {
      const next = await unwrap(
        api.POST("/api/creators/{creator_id}/reindex", { params: { path: { creator_id: id } } }),
      );
      markLocalChange();
      setRows((current) => current.map((r) => (r.id === id ? next : r)));
    } catch (err) {
      setRetryErrors((current) => ({ ...current, [id]: actionErrorMessage(err) }));
    } finally {
      inFlight.current.delete(id);
      setRetrying(new Set(inFlight.current));
    }
  }

  // The Edit sheet: the creator's profile, for its pricing table. `loadSeq` drops the answer
  // for a sheet that was closed or opened on another creator meanwhile.
  const [editing, setEditing] = useState<number | null>(null);
  const [loaded, setLoaded] = useState<{ profile: CreatorProfile } | { error: string } | null>(null);
  const loadSeq = useRef(0);

  async function openEditor(id: number) {
    const mine = ++loadSeq.current;
    setEditing(id);
    setLoaded(null);
    try {
      const profile = await unwrap(api.GET("/api/creators/{creator_id}", { params: { path: { creator_id: id } } }));
      if (mine === loadSeq.current) setLoaded({ profile });
    } catch (err) {
      if (mine === loadSeq.current) setLoaded({ error: actionErrorMessage(err) });
    }
  }

  function closeEditor() {
    loadSeq.current += 1;
    setEditing(null);
    setLoaded(null);
  }

  function replaceRow(c: CreatorSummary) {
    // A poll already in flight must not bring the old row back.
    markLocalChange();
    setRows((current) => current.map((r) => (r.id === c.id ? c : r)));
  }

  const editedRow = rows.find((r) => r.id === editing) ?? null;

  return (
    <>
      <SetupSection
        title="Creators"
        count={rows.length}
        empty="No creators yet. Add one above or import a CSV."
        before={
          <>
            <AddCreatorForm
              entities={entities}
              onAdded={(c) => {
                markLocalChange();
                setRows((current) => [...current.filter((r) => r.id !== c.id), c]);
              }}
            />
            <CsvImport
              path="/api/creators/import"
              label="Import creators from CSV"
              columns="name, agency, is_roster, youtube_channel_id, youtube_handle, tiktok_handle, instagram_handle, notes"
            />
            {unreachable ? (
              <p role="status" className="text-sm text-muted-foreground">
                Can&apos;t check the indexing status. Retrying…
              </p>
            ) : null}
            {stalled ? (
              <p role="status" className="text-sm text-muted-foreground">
                Still indexing. We stopped checking automatically.{" "}
                <button type="button" className="underline" onClick={resume}>
                  Check again
                </button>
              </p>
            ) : null}
          </>
        }
      >
        {rows.map((c) => {
          // Keyed by platform: a creator often uses the same handle on both.
          const handles = [
            ["youtube", c.handles.youtube_handle],
            ["tiktok", c.handles.tiktok_handle],
          ].filter(([, h]) => Boolean(h));
          return (
            <li key={c.id} className={`${ROW} flex-wrap`}>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{c.name}</p>
                <p className="text-sm text-muted-foreground">
                  <span>{owner(c)}</span>
                  {handles.map(([platform, h]) => (
                    <span key={platform}>
                      <span aria-hidden> · </span>
                      {h}
                    </span>
                  ))}
                </p>
                {c.index_status === "failed" ? (
                  <p className="text-sm text-destructive">{c.index_error || "Indexing failed."}</p>
                ) : null}
                <p className="text-sm text-muted-foreground">{pricingSummary(c)}</p>
                {retryErrors[c.id] ? (
                  <p role="alert" className="text-sm text-destructive">
                    {retryErrors[c.id]}
                  </p>
                ) : null}
              </div>
              <CreatorStatus creator={c} onRetry={() => void retry(c.id)} retrying={retrying.has(c.id)} />
              <Button
                type="button"
                variant="outline"
                className="min-h-11 px-4"
                aria-label={`Edit ${c.name}`}
                onClick={() => void openEditor(c.id)}
              >
                Edit
              </Button>
            </li>
          );
        })}
      </SetupSection>
  
      <Sheet open={editing !== null} onOpenChange={(next) => (next ? undefined : closeEditor())}>
        <SheetContent
          side="right"
          className="gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-3xl"
        >
          <SheetHeader className="gap-1 p-6 pr-14">
            <SheetTitle className="text-lg font-semibold">{editedRow?.name ?? "Creator"}</SheetTitle>
            <SheetDescription>Pricing rules and details.</SheetDescription>
          </SheetHeader>
          <div className="flex flex-col gap-6 px-6 pb-6">
            {loaded === null ? (
              <p role="status" className="text-sm text-muted-foreground">
                Loading pricing…
              </p>
            ) : "error" in loaded ? (
              <p role="alert" className="text-sm text-destructive">
                {loaded.error}
              </p>
            ) : (
              <>
                <div>
                  <CreatorDetailsDialog
                    creator={editedRow ?? loaded.profile.creator}
                    entities={entities}
                    onSaved={replaceRow}
                  />
                </div>
                <section aria-labelledby="setup-edit-pricing" className="flex flex-col gap-4">
                  <h3 id="setup-edit-pricing" className="text-base font-semibold">
                    Pricing
                  </h3>
                  <CreatorPricingEditor
                    key={loaded.profile.creator.id}
                    creator={loaded.profile.creator}
                    initial={loaded.profile.pricing}
                    onSaved={replaceRow}
                  />
                </section>
              </>
            )}
          </div>
        </SheetContent>
      </Sheet>
    </>
  );
}
