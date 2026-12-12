"use client";

import { Loader2, Music, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { categoryLabel } from "@/lib/creator-pricing";
import { actionErrorMessage } from "@/lib/setup";
import type { OwnAsset } from "@/lib/vault";

const label = "mb-2 text-xs font-medium text-muted-foreground";

/**
 * A catalog track's theme and the sponsor categories it suits, each with the reason the reading
 * gave. Removing or adding a category saves at once (the categories are then set by hand);
 * "Read the song again" asks the backend to read the lyrics, or the title when there are none.
 * Tier 2 offers the track to a brief in one of its categories. With `autoRead`, a track never
 * read is read once when this mounts (the board passes it for the track just added); `onAutoRead`
 * is called when that first attempt has ended, whether it worked or failed, so it is never
 * repeated: a failure shows the error and "Try again". An attempt cut short by leaving (or by
 * React re-running the effect: StrictMode, Activity) does not count, and starts again.
 */
export function TrackTheme({
  asset,
  categories,
  autoRead = false,
  onAutoRead,
}: {
  asset: OwnAsset;
  categories: readonly string[];
  autoRead?: boolean;
  onAutoRead?: () => void;
}) {
  const router = useRouter();
  const addId = useId();
  const lock = useRef(false);
  const abort = useRef<AbortController | null>(null);
  // The backend's answer to the last change, shown until the refreshed page data arrives.
  const [saved, setSaved] = useState<OwnAsset | null>(null);
  const [pending, setPending] = useState<"read" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const shown = saved ?? asset;
  const chosen = shown.categories;
  const addable = categories.filter((c) => !chosen.includes(c));
  const path = { params: { path: { asset_id: asset.id } } };

  // The asset whose automatic read has ended: a re-run of the effect must not read it again.
  const autoReadDone = useRef<number | null>(null);

  async function run(
    kind: "read" | "save",
    request: (signal: AbortSignal) => Promise<OwnAsset>,
    auto = false,
  ) {
    if (lock.current) return;
    lock.current = true;
    const controller = new AbortController();
    abort.current = controller;
    setPending(kind);
    setError(null);
    try {
      const next = await request(controller.signal);
      if (controller.signal.aborted) return;
      setSaved(next);
      router.refresh();
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(actionErrorMessage(err));
    } finally {
      if (auto && !controller.signal.aborted) {
        autoReadDone.current = asset.id;
        onAutoRead?.();
      }
      if (abort.current === controller) {
        abort.current = null;
        lock.current = false;
        setPending(null);
      }
    }
  }

  function read(auto = false) {
    void run(
      "read",
      (signal) => unwrap(api.POST("/api/own-assets/{asset_id}/read", { ...path, signal })),
      auto,
    );
  }

  function save(next: string[]) {
    void run("save", (signal) =>
      unwrap(api.PATCH("/api/own-assets/{asset_id}", { ...path, body: { categories: next }, signal })),
    );
  }

  // Read a track just added, once. Leaving stops the request and frees the panel, so a re-run
  // of the effect starts the read again instead of leaving "Reading the song…" on screen.
  useEffect(() => {
    if (autoRead && asset.categories_source === "none" && autoReadDone.current !== asset.id) {
      read(true);
    }
    return () => {
      abort.current?.abort();
      abort.current = null;
      lock.current = false;
      setPending(null);
    };
    // Mount only: `read` is recreated each render and reads nothing that changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const neverRead = shown.categories_source === "none" && !shown.theme;
  const busy = pending !== null;

  return (
    <div aria-busy={busy} className="flex flex-col gap-3">
      <div>
        <h3 className={label}>What the song is about</h3>
        {pending === "read" ? (
          <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 aria-hidden className="size-4 animate-spin" />
            Reading the song…
          </p>
        ) : shown.theme ? (
          <p className="text-sm">{shown.theme}</p>
        ) : (
          <p className="text-sm text-muted-foreground">Not read yet.</p>
        )}
        {shown.categories_source === "title" && (
          <p className="mt-1.5 text-xs text-muted-foreground">
            Based on the title only: the video has no lyrics to read.
          </p>
        )}
      </div>

      <div>
        <h3 className={label}>Categories it suits</h3>
        {chosen.length > 0 ? (
          <ul aria-label="Categories it suits" className="flex flex-col gap-2">
            {chosen.map((category) => {
              const reason = shown.category_reasons[category];
              return (
                <li key={category} className="flex flex-col gap-0.5">
                  <span className="inline-flex items-center gap-1 self-start rounded-full border border-border py-0.5 pr-1 pl-2.5 text-xs font-medium">
                    {categoryLabel(category)}
                    <button
                      type="button"
                      aria-label={`Remove ${categoryLabel(category)}`}
                      disabled={busy}
                      onClick={() => save(chosen.filter((c) => c !== category))}
                      className="inline-flex size-6 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                    >
                      <X aria-hidden className="size-3.5" />
                    </button>
                  </span>
                  {reason && <span className="text-xs text-muted-foreground">{reason}</span>}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">
            {neverRead ? "Read the song to find the sponsors it suits." : "No category yet."}
          </p>
        )}
        <p className="mt-1.5 text-xs text-muted-foreground">
          Tier 2 offers this track to a brief in one of these categories.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {addable.length > 0 && (
          <>
            <label htmlFor={addId} className="sr-only">
              Add a category
            </label>
            <select
              id={addId}
              value=""
              disabled={busy}
              onChange={(e) => e.target.value && save([...chosen, e.target.value])}
              className="h-9 min-w-0 rounded-md border border-input bg-transparent px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
            >
              <option value="">Add a category</option>
              {addable.map((c) => (
                <option key={c} value={c}>
                  {categoryLabel(c)}
                </option>
              ))}
            </select>
          </>
        )}
        <Button type="button" variant="outline" disabled={busy} onClick={() => read()} className="min-h-9 gap-1.5 px-3">
          <Music aria-hidden className="size-3.5" />
          {error && neverRead ? "Try again" : neverRead ? "Read the song" : "Read the song again"}
        </Button>
      </div>

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
