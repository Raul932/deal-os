import { STATUS_LABEL, type OfferStatus } from "@/lib/deals";
import { cn } from "@/lib/utils";

const TONE: Record<OfferStatus, string> = {
  draft: "border-border text-muted-foreground",
  sent: "border-primary/40 bg-primary/10 text-primary",
  won: "border-severity-clean/40 bg-severity-clean/10 text-severity-clean",
  lost: "border-severity-hard/40 bg-severity-hard/10 text-severity-hard",
};

/** A deal's status, set by hand: Draft, Sent, Won or Lost. */
export function StatusPill({ status }: { status: OfferStatus }) {
  return (
    <span
      data-status={status}
      className={cn("inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium", TONE[status])}
    >
      {STATUS_LABEL[status]}
    </span>
  );
}
