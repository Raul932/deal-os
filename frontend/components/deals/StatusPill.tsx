import { STATUS_LABEL, type OfferStatus } from "@/lib/deals";
import { cn } from "@/lib/utils";

// v0 `deal-room/deals-list.tsx` `statusTone`.
const TONE: Record<OfferStatus | "archived", string> = {
  draft: "bg-muted text-muted-foreground",
  sent: "bg-primary/15 text-primary",
  won: "bg-clean/15 text-clean",
  lost: "bg-block/15 text-block",
  archived: "bg-muted text-muted-foreground/70",
};

/** A deal's status, set by hand: Draft, Sent, Won or Lost; "Archived" in the Archived view. */
export function StatusPill({ status }: { status: OfferStatus | "archived" }) {
  return (
    <span
      data-status={status}
      className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium", TONE[status])}
    >
      {status === "archived" ? "Archived" : STATUS_LABEL[status]}
    </span>
  );
}
