"use client";

import { Check, CircleAlert, Circle, LoaderCircle, RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { CreatorSummary } from "@/lib/setup";

const LABELS: Record<CreatorSummary["index_status"], string> = {
  pending: "Waiting",
  indexing: "Indexing…",
  ready: "Ready",
  failed: "Failed",
};

function StatusIcon({ status }: { status: CreatorSummary["index_status"] }) {
  const cls = "size-4 shrink-0";
  if (status === "pending") return <Circle aria-hidden className={`${cls} text-muted-foreground`} />;
  if (status === "indexing") return <LoaderCircle aria-hidden className={`${cls} animate-spin motion-reduce:animate-none`} />;
  if (status === "ready") return <Check aria-hidden className={`${cls} text-severity-clean`} />;
  return <CircleAlert aria-hidden className={`${cls} text-destructive`} />;
}

/** A creator's index status in words, announced when it changes; Retry when it failed. */
export function CreatorStatus({
  creator,
  onRetry,
  retrying,
}: {
  creator: CreatorSummary;
  onRetry: () => void;
  retrying: boolean;
}) {
  const failed = creator.index_status === "failed";
  return (
    <div className="flex shrink-0 items-center gap-3">
      <span
        aria-live="polite"
        className={`flex items-center gap-1.5 text-sm ${failed ? "text-destructive" : "text-muted-foreground"}`}
      >
        <StatusIcon status={creator.index_status} />
        {LABELS[creator.index_status]}
      </span>
      {failed ? (
        <Button
          variant="outline"
          className="min-h-11 gap-2 px-4"
          aria-label={`Retry ${creator.name}`}
          disabled={retrying}
          onClick={onRetry}
        >
          <RotateCw aria-hidden className="size-4" />
          {retrying ? "Retrying…" : "Retry"}
        </Button>
      ) : null}
    </div>
  );
}
