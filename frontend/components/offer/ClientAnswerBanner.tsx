import { CircleCheck, Lock, MessageSquare } from "lucide-react";

import { cn } from "@/lib/utils";
import { formatEur, toCents } from "@/lib/pricing";
import { TIER_NAME, sheetDateTime, type ClientAnswer } from "@/lib/share";

/** The Won lock (#131), said on the deal page whenever the deal is Won. */
export const WON_LOCK = "This deal is locked while it is Won. Set the status back to Sent or Draft to change it.";

const BOX = "flex flex-col gap-1 rounded-xl border p-4 text-sm";

/**
 * The client's answer on the deal page (#131). An accept: "Accepted by Maria Enache · 12 Dec
 * 2026, 15:20 · Creators only · €9,457.50", the note, and the Won lock. A change request: the note
 * and that the link stays closed until a new version is saved.
 */
export function ClientAnswerBanner({ answer }: { answer: ClientAnswer }) {
  if (answer.kind === "accepted") {
    const parts = [`Accepted by ${answer.name}`, sheetDateTime(answer.at)];
    if (answer.tier) parts.push(TIER_NAME[answer.tier]);
    if (answer.total_eur != null) parts.push(formatEur(toCents(answer.total_eur)));
    return (
      <section aria-label="Client answer" className={cn(BOX, "border-severity-clean/60 bg-severity-clean/10")}>
        <p className="flex items-center gap-2 font-medium text-severity-clean">
          <CircleCheck aria-hidden className="size-4 shrink-0" />
          <span className="tabular-nums">{parts.join(" · ")}</span>
        </p>
        {answer.note ? <p className="text-muted-foreground">“{answer.note}”</p> : null}
        <p className="text-muted-foreground">{WON_LOCK}</p>
      </section>
    );
  }
  return (
    <section aria-label="Client answer" className={cn(BOX, "border-border bg-card")}>
      <p className="flex items-center gap-2 font-medium">
        <MessageSquare aria-hidden className="size-4 shrink-0" />
        The client asked for changes
      </p>
      <p className="text-muted-foreground">
        {answer.name} · {sheetDateTime(answer.at)}
      </p>
      {answer.note ? <p>“{answer.note}”</p> : null}
      <p className="text-muted-foreground">
        The client link shows this note and no buttons until you save a new version.
      </p>
    </section>
  );
}

/** A Won deal with no accept from the client (the rep set it Won): only the lock. */
export function WonLockNote() {
  return (
    <p className="flex items-center gap-2 rounded-xl border border-border bg-card p-4 text-sm text-muted-foreground">
      <Lock aria-hidden className="size-4 shrink-0" />
      {WON_LOCK}
    </p>
  );
}
