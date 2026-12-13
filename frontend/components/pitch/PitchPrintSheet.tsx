"use client";

import { useSearchParams } from "next/navigation";
import { useSyncExternalStore } from "react";

import { PrintButton } from "@/components/share/PrintButton";
import { takePrintPayload, type PrintPayload } from "@/lib/pitch";

export const GONE = "This pitch is no longer here. Open it again from DealSeek.";

// The payload is read once and removed from storage, so a reload or a second tab finds nothing.
// The result is kept per key for this page: React may read it more than once (Strict Mode,
// re-renders) and must get the same answer every time.
const taken = new Map<string, PrintPayload | null>();

function readOnce(key: string): PrintPayload | null {
  if (!taken.has(key)) taken.set(key, key ? takePrintPayload(key) : null);
  return taken.get(key) ?? null;
}

const noSubscribe = () => () => {};

/** One A4 page of a pitch as the rep edited it in the pitch modal (#37). */
export function PitchPrintSheet() {
  const key = useSearchParams().get("key") ?? "";
  // undefined on the server and while hydrating: storage only exists in the browser.
  const payload = useSyncExternalStore(
    noSubscribe,
    () => readOnce(key),
    () => undefined,
  );

  if (payload === undefined) return <PitchPrintSkeleton />;
  if (payload === null) {
    return (
      <p role="alert" className="mx-auto max-w-xl rounded-lg border border-border bg-card p-6 text-sm">
        {GONE}
      </p>
    );
  }
  return <PitchSheet payload={payload} />;
}

function PitchSheet({ payload }: { payload: PrintPayload }) {
  const paragraphs = payload.body.split(/\n\s*\n/).filter((p) => p.trim());
  return (
    <article
      aria-labelledby="pitch-subject"
      className="mx-auto flex w-full max-w-3xl flex-col gap-6 rounded-lg border border-border bg-card p-6 text-sm shadow-sm sm:p-10 print:max-w-none print:rounded-none print:border-0 print:p-0 print:shadow-none"
    >
      {/* One A4 page; this rule only exists while the pitch sheet is on screen. */}
      <style>{"@media print { @page { size: A4; margin: 18mm; } }"}</style>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Pitch · {payload.brand}</p>
          {payload.to ? <p className="text-muted-foreground">To: {payload.to}</p> : null}
          <h1 id="pitch-subject" className="mt-2 text-xl font-semibold tracking-tight">
            {payload.subject}
          </h1>
        </div>
        <PrintButton auto />
      </header>
      <div className="flex flex-col gap-3 leading-relaxed">
        {paragraphs.map((p, i) => (
          <p key={i} className="whitespace-pre-line">
            {p.trim()}
          </p>
        ))}
      </div>
      {payload.evidence.length > 0 ? (
        <section aria-labelledby="pitch-evidence" className="keep-together flex flex-col gap-2">
          <h2 id="pitch-evidence" className="text-base font-semibold">
            Evidence
          </h2>
          <ul className="flex list-disc flex-col gap-1 pl-5 break-words text-muted-foreground">
            {payload.evidence.map((line, i) => (
              <li key={i} className="keep-together">
                {line}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </article>
  );
}

export function PitchPrintSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading the pitch"
      className="mx-auto flex w-full max-w-3xl flex-col gap-4 rounded-lg border border-border bg-card p-10"
    >
      <div className="h-5 w-40 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="h-7 w-64 animate-pulse rounded bg-muted motion-reduce:animate-none" />
      <div className="mt-4 h-40 animate-pulse rounded bg-muted motion-reduce:animate-none" />
    </div>
  );
}
