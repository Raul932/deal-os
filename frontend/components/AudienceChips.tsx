import { Fragment } from "react";
import { BadgeCheck } from "lucide-react";
import { cn } from "cn";
import { audienceChips, sourceLabel, type Audience } from "@/lib/audience";
import { Pill } from "./bits";

/**
 * v0's one audience line: where the audience came from (a check before a verified one), then
 * its top age band and country, joined by " · ". Nothing without an audience.
 */
export function AudienceChips({
  audience,
  className,
}: {
  audience: Audience | null | undefined;
  className?: string;
}) {
  if (!audience) return null;
  const verified = audience.source === "verified";
  const parts = [sourceLabel(audience), ...audienceChips(audience)];
  return (
    <ul
      aria-label="Audience"
      className={cn("flex flex-wrap items-center gap-x-1 text-xs text-muted-foreground", className)}
    >
      {parts.map((part, i) => (
        <Fragment key={part}>
          {i > 0 && (
            <li aria-hidden className="list-none">
              ·
            </li>
          )}
          <li data-source={i === 0 ? audience.source : undefined} className="flex items-center gap-1">
            {i === 0 && verified && <BadgeCheck aria-hidden className="size-3.5 text-clean" />}
            {part}
          </li>
        </Fragment>
      ))}
    </ul>
  );
}

/** "Verified audience", "Verified (imported)" or "Estimated · {level} confidence", as v0's pill. */
export function AudienceSourceBadge({ audience }: { audience: Audience }) {
  const verified = audience.source === "verified";
  return (
    <Pill tone={verified ? "clean" : "warn"}>
      {sourceLabel(audience)}
    </Pill>
  );
}
