import { CircleAlert, CircleCheck, CircleDashed, CircleX, type LucideIcon } from "lucide-react";
import { VERDICT_LABEL, type Verdict } from "@/lib/prospects";
import { cn } from "@/lib/utils";

const STYLE: Record<Verdict, { icon: LucideIcon; className: string }> = {
  confirmed: { icon: CircleCheck, className: "border-severity-clean/30 bg-severity-clean/15 text-severity-clean" },
  doubtful: { icon: CircleAlert, className: "border-severity-soft/30 bg-severity-soft/15 text-severity-soft" },
  rejected: { icon: CircleX, className: "border-severity-hard/30 bg-severity-hard/15 text-severity-hard" },
  unchecked: { icon: CircleDashed, className: "border-border text-muted-foreground" },
};

/** The profile check's verdict: an icon and a word, so colour is never the only signal. */
export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const { icon: Icon, className } = STYLE[verdict];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-sm font-medium",
        className,
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {VERDICT_LABEL[verdict]}
    </span>
  );
}
