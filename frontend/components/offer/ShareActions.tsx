"use client";

import { Check, FileDown, Link2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";

const ACTION = "min-h-11 gap-2 px-4";
const COPIED_MS = 2500;

type CopyState = { kind: "idle" } | { kind: "copied" } | { kind: "failed"; url: string };

/**
 * The deal page's client actions: copy the client link (`/share/{token}`), or open it with
 * `?print=1` to save it as a PDF. With unsaved edits both say the client sees the last save.
 */
export function ShareActions({ token, unsaved }: { token: string; unsaved: number }) {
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

  return (
    <>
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
      {copy.kind === "failed" && (
        <label className="flex basis-full flex-col items-end gap-1 text-xs text-muted-foreground">
          Copying didn&apos;t work here. Copy the link yourself:
          <input
            readOnly
            value={copy.url}
            onFocus={(event) => event.currentTarget.select()}
            className="h-9 w-full max-w-md rounded-lg border border-input bg-card px-2.5 text-sm text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </label>
      )}
      {unsaved > 0 && (
        <p className="basis-full text-right text-xs text-muted-foreground">
          Save first: the client sees the last saved offer.
        </p>
      )}
    </>
  );
}
