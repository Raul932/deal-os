import type { PillTone } from "@/components/bits";
import type { LedgerTone } from "./creators";

/** The pill tone per ledger tone, as v0 draws the exposure timeline and the evidence popup. */
export const LEDGER_PILL: Record<LedgerTone, PillTone> = {
  hard: "block",
  soft: "warn",
  clean: "clean",
  neutral: "muted",
};

/** The timeline dot's colour per ledger tone. */
export const LEDGER_DOT: Record<LedgerTone, string> = {
  hard: "bg-block",
  soft: "bg-warn",
  clean: "bg-clean",
  neutral: "bg-muted-foreground",
};
