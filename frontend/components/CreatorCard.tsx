import Link from "next/link";
import { cardBadges, formatEngagement, formatViews, type CreatorSummary } from "@/lib/creators";
import { AudienceChips } from "./AudienceChips";
import { Pill } from "./bits";
import { CreatorAvatar } from "./CreatorAvatar";

/**
 * A roster or market creator in the Creators list, as v0's card; the whole card opens the
 * profile (a drawer over the list). `index` staggers the card's rise into view.
 */
export function CreatorCard({ creator, index = 0 }: { creator: CreatorSummary; index?: number }) {
  return (
    <Link
      href={`/creators/${creator.id}`}
      scroll={false}
      className="flex animate-rise flex-col gap-4 rounded-xl border border-border bg-card p-4 text-left outline-none transition hover:-translate-y-0.5 hover:border-primary/50 focus-visible:ring-3 focus-visible:ring-ring/50"
      style={{ animationDelay: `${index * 40}ms` }}
    >
      <div className="flex items-center gap-3">
        <CreatorAvatar
          name={creator.name}
          src={creator.avatar_url}
          size="md"
          className="size-14 rounded-xl"
        />
        <div className="flex min-w-0 flex-col">
          <span className="truncate font-semibold">{creator.name}</span>
          <span className="truncate text-xs text-muted-foreground">
            {[creator.entity_name, creator.is_roster ? "Roster" : "Market creator"]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-2">
        <Metric value={formatViews(creator.median_views_10)} caption="median views · last 10" />
        <Metric value={formatEngagement(creator.comments_to_views)} caption="comments per view" />
      </dl>

      <AudienceChips audience={creator.audience} />

      <ul className="flex flex-wrap gap-1.5">
        {cardBadges(creator).map((badge) => (
          <li key={badge.label}>
            {/* Not a button: on the card the click belongs to the whole card. */}
            <Pill tone={badge.tone === "hard" ? "warn" : "muted"}>{badge.label}</Pill>
          </li>
        ))}
      </ul>
    </Link>
  );
}

function Metric({ value, caption }: { value: string; caption: string }) {
  return (
    <div className="flex flex-col-reverse">
      <dt className="text-[11px] text-muted-foreground">{caption}</dt>
      <dd className="num text-xl font-semibold">{value}</dd>
    </div>
  );
}
