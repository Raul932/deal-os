"use client";

import { Check, FileDown, FileText, Link2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";

const ACTION = "min-h-11 gap-2 px-4";
const COPIED_MS = 2500;

type CopyState = { kind: "idle" } | { kind: "copied" } | { kind: "failed"; url: string };

/**
 * The deal page's client actions: copy the client link (`/share/{token}`), or open it with
 * `?print=1` to save it as a PDF. With unsaved edits both say the client sees the last save.
 * "Contract draft" opens the printable draft built from the saved offer (`/contract/{id}`, #131),
 * at every status.
 */
export function ShareActions({ offerId, token, unsaved }: { offerId: number; token: string; unsaved: number }) {
  const [copy, setCopy] = useState<CopyState>({ kind: "idle" });
  const path = `/share/${token}`;

  useEffect(() => {
    if (copy.kind !== "copied") return;
    const timer = window.setTimeout(() => setCopy({ kind: "idle" }), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copy]);

  async function copyLink() {
    const url = `${window.location.origin}${path}`;
    try {
      // No clipboard outside a secure context: the TypeError lands in the catch too.
      await navigator.clipboard.writeText(url);
      setCopy({ kind: "copied" });
    } catch {
      setCopy({ kind: "failed", url });
    }
  }

  // The hint and the fallback field hang under the buttons from `sm` up, so the header's row
  // keeps its place; on a phone they wrap into the flow.
  return (
    <div className="relative flex flex-wrap items-center justify-end gap-2">
      <a
        href={`/contract/${offerId}`}
        target="_blank"
        rel="noopener noreferrer"
        className={buttonVariants({ variant: "outline", className: ACTION })}
      >
        <FileText aria-hidden className="size-4" />
        Contract draft
      </a>
      <a
        href={`${path}?print=1`}
        target="_blank"
        rel="noopener noreferrer"
        className={buttonVariants({ variant: "outline", className: ACTION })}
      >
        <FileDown aria-hidden className="size-4" />
        Export PDF
      </a>
      <Button className={ACTION} onClick={() => void copyLink()}>
        {copy.kind === "copied" ? <Check aria-hidden className="size-4" /> : <Link2 aria-hidden className="size-4" />}
        {copy.kind === "copied" ? "Link copied" : "Copy client link"}
      </Button>
      <span role="status" className="sr-only">
        {copy.kind === "copied" ? "Client link copied" : ""}
      </span>
      {copy.kind === "failed" ? (
        <label className="z-10 flex basis-full flex-col gap-1.5 rounded-lg border border-border bg-popover p-3 text-xs text-muted-foreground shadow-lg sm:absolute sm:top-full sm:right-0 sm:mt-2 sm:w-96">
          Copying didn&apos;t work here. Copy the link yourself:
          <input
            readOnly
            autoFocus
            value={copy.url}
            onFocus={(event) => event.currentTarget.select()}
            onBlur={() => setCopy({ kind: "idle" })}
            className="h-9 w-full rounded-lg border border-input bg-card px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </label>
      ) : unsaved > 0 ? (
        <p className="basis-full text-right text-xs text-muted-foreground sm:absolute sm:top-full sm:right-0 sm:mt-1.5 sm:whitespace-nowrap">
          Save first: the client sees the last saved offer.
        </p>
      ) : null}
    </div>
  );
}
