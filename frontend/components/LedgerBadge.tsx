"use client";

import { useState } from "react";
import { categoryLabel } from "@/lib/creator-pricing";
import type { LedgerBadgeSpec } from "@/lib/creators";
import { exposureMedia, formatPostedAt, type Exposure } from "@/lib/exposure";
import { LEDGER_PILL } from "@/lib/ledger-tone";
import { preconnectYouTube } from "@/lib/preconnect";
import { Pill } from "./bits";
import { EvidenceViewer } from "./EvidenceViewer";

const PLATFORM_LABEL: Record<Exposure["platform"], string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

/**
 * One exposure on the creator's timeline, as v0's item: date and platform, brand and category,
 * the matched text and the ledger pill. The whole item is the button that opens its evidence.
 */
export function LedgerBadge({ exposure, spec }: { exposure: Exposure; spec: LedgerBadgeSpec }) {
  const [open, setOpen] = useState(false);
  const tone = LEDGER_PILL[spec.tone];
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
        className="flex w-full flex-col gap-1 rounded-md text-left outline-none transition hover:opacity-80 focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <span className="num text-xs text-muted-foreground">
          <time dateTime={exposure.posted_at}>{formatPostedAt(exposure.posted_at)}</time> ·{" "}
          {PLATFORM_LABEL[exposure.platform]}
        </span>
        <span className="text-sm font-medium">
          {exposure.brand}{" "}
          <span className="font-normal text-muted-foreground">· {categoryLabel(exposure.category)}</span>
        </span>
        {exposure.matched_text && (
          <span className="text-sm text-muted-foreground italic">“{exposure.matched_text}”</span>
        )}
        <Pill tone={tone} className="w-fit">
          {spec.label}
        </Pill>
      </button>
      <EvidenceViewer
        exposure={exposure}
        label={spec.label}
        tone={tone}
        open={open}
        onOpenChange={setOpen}
      />
    </>
  );
}
