import { CreatorAvatar } from "@/components/CreatorAvatar";
import { SeverityBadge, SeverityPill } from "@/components/SeverityBadge";
import type { OfferCreator } from "@/lib/offer-state";

/** A creator the brand cannot have: one line with the reason, and the badge that opens the evidence. */
export function BlockedRow({ creator }: { creator: OfferCreator }) {
  const finding = creator.findings[0];
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <CreatorAvatar name={creator.name} src={creator.avatar_url ?? null} size="sm" />
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{creator.name}</p>
        {finding ? <p className="text-xs text-muted-foreground">{finding.reason}</p> : null}
      </div>
      {finding?.exposure ? (
        <SeverityBadge exposure={finding.exposure} severity={finding.severity} />
      ) : (
        <SeverityPill severity={finding?.severity ?? creator.severity} />
      )}
    </li>
  );
}
