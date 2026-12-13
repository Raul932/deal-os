"use client";

import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { SPEND_FORMULA } from "@/lib/radar";

/** The campaign's spend estimate; hover or focus shows how it is computed. */
export function SpendEstimate({ label, note = SPEND_FORMULA }: { label: string; note?: string }) {
  return (
    <TooltipProvider delay={300}>
      <Tooltip>
        <TooltipTrigger
          render={
            <span
              tabIndex={0}
              className="cursor-help rounded-sm underline decoration-dotted underline-offset-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
            />
          }
        >
          {label}
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">{note}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
