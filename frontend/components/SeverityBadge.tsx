"use client";

import { useState } from "react";
import { cn } from "cn";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  SEVERITY_META,
  exposureMedia,
  type Exposure,
  type Severity,
  type SeverityTone,
} from "@/lib/exposure";
import { preconnectYouTube } from "@/lib/preconnect";
import { EvidenceViewer } from "./EvidenceViewer";

const TONE_CLASSES: Record<SeverityTone, string> = {
  hard: "bg-severity-hard/15 text-severity-hard border-severity-hard/30",
  soft: "bg-severity-soft/15 text-severity-soft border-severity-soft/30",
  clean: "bg-severity-clean/15 text-severity-clean border-severity-clean/30",
};

export function SeverityBadge({ exposure, severity }: { exposure: Exposure; severity: Severity }) {
  const [open, setOpen] = useState(false);
  const { label, tone, icon: Icon, description } = SEVERITY_META[severity];
  // Warm up YouTube before the click so the evidence video starts sooner.
  const warmUp = exposureMedia(exposure).kind === "youtube" ? preconnectYouTube : undefined;

  return (
    <>
      <TooltipProvider delay={300}>
        <Tooltip>
          <TooltipTrigger
            render={
              <button
                type="button"
                data-tone={tone}
                onClick={() => setOpen(true)}
                onPointerEnter={warmUp}
                onFocus={warmUp}
                className={cn(
                  "inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3 text-sm font-medium outline-none transition-colors hover:brightness-125 focus-visible:ring-3 focus-visible:ring-ring/50",
                  TONE_CLASSES[tone],
                )}
              />
            }
          >
            <Icon aria-hidden className="size-4" />
            {label}
          </TooltipTrigger>
          <TooltipContent>{description}</TooltipContent>
        </Tooltip>
      </TooltipProvider>
      <EvidenceViewer exposure={exposure} label={label} open={open} onOpenChange={setOpen} />
    </>
  );
}

/** The same badge without evidence to open: for a finding with no exposure, or "Clean". */
export function SeverityPill({ severity }: { severity: Severity }) {
  const { label, tone, icon: Icon } = SEVERITY_META[severity];
  return (
    <span
      data-tone={tone}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3 text-sm font-medium",
        TONE_CLASSES[tone],
      )}
    >
      <Icon aria-hidden className="size-4" />
      {label}
    </span>
  );
}
