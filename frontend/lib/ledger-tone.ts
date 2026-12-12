import { CircleCheck, Megaphone, OctagonX, TriangleAlert, type LucideIcon } from "lucide-react";

import type { LedgerTone } from "./creators";

/** Colour and icon per ledger tone. hard / soft / clean match `SeverityBadge`'s tones. */
export const LEDGER_TONE: Record<LedgerTone, { classes: string; icon: LucideIcon }> = {
  hard: {
    classes: "bg-severity-hard/15 text-severity-hard border-severity-hard/30",
    icon: OctagonX,
  },
  soft: {
    classes: "bg-severity-soft/15 text-severity-soft border-severity-soft/30",
    icon: TriangleAlert,
  },
  clean: {
    classes: "bg-severity-clean/15 text-severity-clean border-severity-clean/30",
    icon: CircleCheck,
  },
  neutral: {
    classes: "bg-muted text-muted-foreground border-border",
    icon: Megaphone,
  },
};
