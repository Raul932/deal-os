import { BadgeCheck, Users } from "lucide-react";
import { cn } from "cn";
import { audienceChips, sourceLabel, type Audience } from "@/lib/audience";

const PILL = "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm font-medium";

/** Where the audience came from, then its top age band and country. Nothing without one. */
export function AudienceChips({
  audience,
  className,
}: {
  audience: Audience | null | undefined;
  className?: string;
}) {
  if (!audience) return null;
  return (
    <ul aria-label="Audience" className={cn("flex flex-wrap gap-2", className)}>
      <li>
        <AudienceSourceBadge audience={audience} />
      </li>
      {audienceChips(audience).map((chip) => (
        <li key={chip}>
          <span className={cn(PILL, "border-border text-foreground tabular-nums")}>{chip}</span>
        </li>
      ))}
    </ul>
  );
}

/** "Verified audience", "Verified (imported)" or "Estimated · {level} confidence". */
export function AudienceSourceBadge({ audience }: { audience: Audience }) {
  const verified = audience.source === "verified";
  const Icon = verified ? BadgeCheck : Users;
  return (
    <span
      data-source={audience.source}
      className={cn(
        PILL,
        verified
          ? "border-severity-clean/30 bg-severity-clean/15 text-severity-clean"
          : "border-border bg-muted text-muted-foreground",
      )}
    >
      <Icon aria-hidden className="size-4" />
      {sourceLabel(audience)}
    </span>
  );
}
