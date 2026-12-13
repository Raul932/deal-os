import { Target } from "lucide-react";

import { STAGE_LABEL, type FunnelStage } from "@/lib/funnel";
import { cn } from "@/lib/utils";

/**
 * An offer line's funnel role (#131): "Awareness"; with `serves`, "Awareness · serves the brief"
 * in the clean colour. Nothing for a line with no role. Shown only: the role prices, scores and
 * orders nothing.
 */
export function RoleChip({
  role,
  serves = false,
  className,
}: {
  role: FunnelStage | null | undefined;
  serves?: boolean;
  className?: string;
}) {
  if (!role) return null;
  return (
    <span
      data-role={role}
      data-serves={serves}
      className={cn(
        "inline-flex w-fit items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        serves
          ? "border-severity-clean/30 bg-severity-clean/15 text-severity-clean"
          : "border-border bg-muted text-muted-foreground",
        className,
      )}
    >
      <Target aria-hidden className="size-3.5" />
      {serves ? `${STAGE_LABEL[role]} · serves the brief` : STAGE_LABEL[role]}
    </span>
  );
}
