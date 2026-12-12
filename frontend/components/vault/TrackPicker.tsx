"use client";

import { Check, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { api, unwrap } from "@/lib/api";
import { actionErrorMessage } from "@/lib/setup";
import { cn } from "@/lib/utils";
import { viewsLabel, type TrackCandidate } from "@/lib/vault";

/** How long typing must pause before the picker asks the backend. */
export const PICKER_DELAY_MS = 200;

/**
 * The label artists' YouTube videos that are not tracks yet, most viewed first
 * (`GET /api/own-assets/track-candidates`). Picking a row hands it to `onPick`; picking the
 * picked row again hands `null`.
 */
export function TrackPicker({
  value,
  onPick,
  disabled = false,
}: {
  value: number | null;
  onPick(c: TrackCandidate | null): void;
  disabled?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<TrackCandidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // The picked row stays shown while a new search is typed, so the choice is never hidden.
  const [picked, setPicked] = useState<TrackCandidate | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      unwrap(
        api.GET("/api/own-assets/track-candidates", {
          params: { query: { q: query.trim() } },
          signal: controller.signal,
        }),
      ).then(
        (rows) => {
          if (controller.signal.aborted) return;
          setCandidates(rows);
          setError(null);
          setLoading(false);
        },
        (err: unknown) => {
          if (controller.signal.aborted) return;
          setCandidates([]);
          setError(actionErrorMessage(err));
          setLoading(false);
        },
      );
    }, PICKER_DELAY_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  function pick(c: TrackCandidate) {
    const next = c.content_item_id === value ? null : c;
    setPicked(next);
    onPick(next);
  }

  const shown =
    picked && picked.content_item_id === value && !candidates.some((c) => c.content_item_id === value)
      ? [picked, ...candidates]
      : candidates;

  return (
    <div className="flex flex-col gap-2">
      <div className="relative">
        <Search
          aria-hidden
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
        />
        <input
          type="search"
          aria-label="Search the label's videos"
          placeholder="Search by video title"
          value={query}
          disabled={disabled}
          onChange={(e) => {
            setQuery(e.target.value);
            setLoading(true);
          }}
          className="h-10 w-full rounded-lg border border-input bg-background pr-3 pl-9 text-sm outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        />
      </div>
      <div aria-busy={loading} className="max-h-52 overflow-y-auto rounded-lg border border-border">
        {shown.length > 0 ? (
          <ul aria-label="The label's videos">
            {shown.map((c) => {
              const on = c.content_item_id === value;
              return (
                <li key={c.content_item_id} className="border-b border-border last:border-b-0">
                  <button
                    type="button"
                    aria-pressed={on}
                    disabled={disabled}
                    onClick={() => pick(c)}
                    className={cn(
                      "flex w-full items-center gap-3 px-3 py-2 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset disabled:opacity-50",
                      on ? "bg-primary/10" : "hover:bg-muted/40",
                    )}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{c.title}</span>
                      <span className="block truncate text-xs text-muted-foreground">{c.artist}</span>
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{c.views != null ? viewsLabel(c.views) : "views unknown"}</span>
                    {on && <Check aria-hidden className="size-4 shrink-0 text-primary" />}
                  </button>
                </li>
              );
            })}
          </ul>
        ) : loading || !error ? (
          <p className="px-3 py-4 text-center text-sm text-muted-foreground">
            {loading
              ? "Looking for videos…"
              : query.trim()
                ? "No video of the label's artists matches."
                : "No indexed video of the label's artists is left to add."}
          </p>
        ) : null}
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
