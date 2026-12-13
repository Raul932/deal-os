import Link from "next/link";
import { cn } from "cn";
import {
  cardBadges,
  formatEngagement,
  formatViews,
  type CreatorSummary,
  type LedgerBadgeSpec,
} from "@/lib/creators";
import { LEDGER_TONE } from "@/lib/ledger-tone";
import { AudienceChips } from "./AudienceChips";
import { CreatorAvatar } from "./CreatorAvatar";

/** A roster or watchlist creator in the Creators list; the whole card opens the profile. */
export function CreatorCard({ creator }: { creator: CreatorSummary }) {
  return (
    <Link
      href={`/creators/${creator.id}`}
      className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5 outline-none transition-colors hover:border-ring/60 focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <div className="flex items-center gap-3">
        <CreatorAvatar name={creator.name} src={creator.avatar_url} size="md" />
        <div className="min-w-0">
          <p className="truncate font-semibold">{creator.name}</p>
          {creator.entity_name && (
            <p className="truncate text-sm text-muted-foreground">{creator.entity_name}</p>
          )}
        </div>
        {!creator.is_roster && (
          <span className="ml-auto shrink-0 whitespace-nowrap rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
            Market creator
          </span>
        )}
      </div>

      <dl className="grid grid-cols-2 gap-3">
        <Metric value={formatViews(creator.median_views_10)} caption="median views, last 10" />
        <Metric value={formatEngagement(creator.comments_to_views)} caption="comments per view" />
      </dl>

      <AudienceChips audience={creator.audience} />

      <ul className="flex flex-wrap gap-2">
        {cardBadges(creator).map((badge) => (
          <li key={badge.label}>
            <LedgerPill badge={badge} />
          </li>
        ))}
      </ul>
    </Link>
  );
}

function Metric({ value, caption }: { value: string; caption: string }) {
  return (
    <div className="flex flex-col-reverse">
      <dt className="text-xs text-muted-foreground">{caption}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

/** A non-interactive ledger badge: on the card the click belongs to the whole card. */
function LedgerPill({ badge }: { badge: LedgerBadgeSpec }) {
  const { classes, icon: Icon } = LEDGER_TONE[badge.tone];
  return (
    <span
      data-tone={badge.tone}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm font-medium",
        classes,
      )}
    >
      <Icon aria-hidden className="size-4" />
      {badge.label}
    </span>
  );
}
