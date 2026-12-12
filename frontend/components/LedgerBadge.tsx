"use client";

import { useState } from "react";
import { cn } from "cn";
import type { LedgerBadgeSpec } from "@/lib/creators";
import { exposureMedia, type Exposure } from "@/lib/exposure";
import { LEDGER_TONE } from "@/lib/ledger-tone";
import { preconnectYouTube } from "@/lib/preconnect";
import { EvidenceViewer } from "./EvidenceViewer";

/** One exposure's ledger badge on the creator timeline; a click opens its evidence. */
export function LedgerBadge({ exposure, spec }: { exposure: Exposure; spec: LedgerBadgeSpec }) {
  const [open, setOpen] = useState(false);
  const { classes, icon: Icon } = LEDGER_TONE[spec.tone];
  // Warm up YouTube before the click so the evidence video starts sooner.
  const warmUp = exposureMedia(exposure).kind === "youtube" ? preconnectYouTube : undefined;

  return (
    <>
      <button
        type="button"
        data-tone={spec.tone}
        onClick={() => setOpen(true)}
        onPointerEnter={warmUp}
        onFocus={warmUp}
        className={cn(
          "inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3 text-sm font-medium outline-none transition-colors hover:brightness-125 focus-visible:ring-3 focus-visible:ring-ring/50",
          classes,
        )}
      >
        <Icon aria-hidden className="size-4" />
        {spec.label}
      </button>
      <EvidenceViewer exposure={exposure} label={spec.label} open={open} onOpenChange={setOpen} />
    </>
  );
}
