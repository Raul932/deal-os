import Link from "next/link";
import { CooldownList } from "@/components/radar/CooldownList";
import { FutureStars } from "@/components/radar/FutureStars";
import { RadarFeed } from "@/components/radar/RadarFeed";
import type { ProspectFilter } from "@/lib/prospects";
import { cn } from "@/lib/utils";

type Tab = "campaigns" | "future-stars" | "cooldowns";
type SearchParams = Record<string, string | string[] | undefined>;

const TABS: { key: Tab; label: string; href: string }[] = [
  { key: "campaigns", label: "Campaigns", href: "/radar" },
  { key: "future-stars", label: "Future Stars", href: "/radar?tab=future-stars" },
  { key: "cooldowns", label: "Cooldowns", href: "/radar?tab=cooldowns" },
];

/** Market Radar's views, chosen by `?tab=`: the campaign feed, Future Stars, or the cooldowns ending soon. */
export async function RadarTabs({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const tab: Tab =
    params.tab === "future-stars" || params.tab === "cooldowns" ? params.tab : "campaigns";
  const filter: ProspectFilter =
    params.filter === "shortlisted" || params.filter === "confirmed" ? params.filter : "all";

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Market Radar views" className="flex gap-1 border-b border-border">
        {TABS.map((t) => (
          <Link
            key={t.key}
            href={t.href}
            aria-current={tab === t.key ? "page" : undefined}
            className={cn(
              "-mb-px inline-flex min-h-11 items-center border-b-2 px-4 text-sm font-medium",
              tab === t.key
                ? "border-foreground text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
          </Link>
        ))}
      </nav>
      {tab === "future-stars" ? (
        <FutureStars filter={filter} />
      ) : tab === "cooldowns" ? (
        <CooldownList />
      ) : (
        <RadarFeed />
      )}
    </div>
  );
}
