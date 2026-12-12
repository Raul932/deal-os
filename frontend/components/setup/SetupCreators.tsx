"use client";

import { useState } from "react";

import type { CreatorSummary, Entity } from "@/lib/setup";
import { AddCreatorForm } from "./AddCreatorForm";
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

  return (
    <SetupSection
      title="Creators"
      count={rows.length}
      empty="No creators yet. Add one above or import a CSV."
      before={
        <AddCreatorForm
          entities={entities}
          onAdded={(c) => setRows((current) => [...current.filter((r) => r.id !== c.id), c])}
        />
      }
    >
      {rows.map((c) => {
        const handles = [c.handles.youtube_handle, c.handles.tiktok_handle].filter(Boolean);
        return (
          <li key={c.id} className={`${ROW} flex-wrap`}>
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{c.name}</p>
              <p className="text-sm text-muted-foreground">
                <span>{owner(c)}</span>
                {handles.map((h) => (
                  <span key={h}>
                    <span aria-hidden> · </span>
                    {h}
                  </span>
                ))}
              </p>
              {c.index_status === "failed" ? (
                <p className="text-sm text-destructive">{c.index_error || "Indexing failed."}</p>
              ) : null}
            </div>
            <CreatorStatus creator={c} onRetry={() => {}} retrying={false} />
          </li>
        );
      })}
    </SetupSection>
  );
}
