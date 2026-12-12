"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { api, unwrap } from "@/lib/api";
import { actionErrorMessage, type CreatorSummary, type Entity } from "@/lib/setup";
import { useCreatorPolling } from "@/lib/use-creator-polling";
import { AddCreatorForm } from "./AddCreatorForm";
import { CsvImport } from "./CsvImport";
import { CreatorStatus } from "./CreatorStatus";
import { ROW, SetupSection } from "./SetupSection";

function owner(c: CreatorSummary): string {
  if (!c.is_roster) return "Watchlist";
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

  return (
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
              {retryErrors[c.id] ? (
                <p role="alert" className="text-sm text-destructive">
                  {retryErrors[c.id]}
                </p>
              ) : null}
            </div>
            <CreatorStatus creator={c} onRetry={() => void retry(c.id)} retrying={retrying.has(c.id)} />
          </li>
        );
      })}
    </SetupSection>
  );
}
