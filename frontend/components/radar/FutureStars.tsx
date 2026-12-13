import Link from "next/link";
import { io } from "next/cache";
import { ChevronRight } from "lucide-react";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import {
  checkProgress,
  splitProspects,
  verdictOf,
  type Prospect,
  type ProspectFilter,
} from "@/lib/prospects";
import { cn } from "@/lib/utils";
import { DiscoverButton } from "./DiscoverButton";
import { ProfileCheckStrip } from "./ProfileCheckStrip";
import { ProspectCard } from "./ProspectCard";

const FILTERS: { key: ProspectFilter; label: string; href: string }[] = [
  { key: "all", label: "All", href: "/radar?tab=future-stars" },
  { key: "confirmed", label: "Confirmed", href: "/radar?tab=future-stars&filter=confirmed" },
  { key: "shortlisted", label: "Shortlisted", href: "/radar?tab=future-stars&filter=shortlisted" },
];

const EMPTY: Record<ProspectFilter, { title: string; hint: string }> = {
  all: {
    title: "No prospects yet.",
    hint: "Run Discover to search TikTok, YouTube and Influencers.club.",
  },
  confirmed: {
    title: "No confirmed prospects yet.",
    hint: "Prepare the next 10, run the Chrome profile check, then load the check results.",
  },
  shortlisted: {
    title: "No one shortlisted yet.",
    hint: "Shortlist a prospect to keep the ones to contact first here.",
  },
};

/** New Romanian creators discovery found, not on the roster or the watchlist. */
export async function FutureStars({ filter }: { filter: ProspectFilter }) {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let prospects: Prospect[];
  try {
    prospects = await unwrap(serverApi.GET("/api/radar/future-stars/prospects"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  // Rejected prospects leave the main list and the counts; they get their own group below.
  const { main, rejected } = splitProspects(prospects);
  const progress = checkProgress(prospects);
  const byFilter: Record<ProspectFilter, Prospect[]> = {
    all: main,
    confirmed: main.filter((p) => verdictOf(p) === "confirmed"),
    shortlisted: main.filter((p) => p.status === "shortlisted"),
  };
  const shown = byFilter[filter];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex max-w-2xl flex-col gap-2">
          <p className="text-sm">
            New Romanian creators from TikTok and YouTube searches and the Influencers.club database,
            not on your roster or market creators.
          </p>
          <p className="text-sm text-muted-foreground">Ranking and brand-safety check: coming next.</p>
          <nav aria-label="Filter prospects" className="flex flex-wrap gap-1">
            {FILTERS.map(({ key, label, href }) => (
              <Link
                key={key}
                href={href}
                aria-current={filter === key ? "page" : undefined}
                className={cn(
                  "inline-flex min-h-11 items-center rounded-lg px-3 text-sm tabular-nums",
                  filter === key
                    ? "bg-secondary font-medium text-secondary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {`${label} (${byFilter[key].length})`}
              </Link>
            ))}
          </nav>
        </div>
        <DiscoverButton />
      </div>
      {progress.total > 0 && <ProfileCheckStrip checked={progress.checked} total={progress.total} />}
      {shown.length === 0 ? (
        <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
          <p className="font-medium">{EMPTY[filter].title}</p>
          <p className="mt-1 text-sm text-muted-foreground">{EMPTY[filter].hint}</p>
        </div>
      ) : (
        <ul aria-label="Prospects" className="grid gap-4 xl:grid-cols-2">
          {shown.map((p) => (
            <ProspectCard key={p.id} prospect={p} />
          ))}
        </ul>
      )}
      {rejected.length > 0 && (
        <details className="group">
          <summary className="inline-flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-lg pr-2 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
            <ChevronRight
              aria-hidden
              className="size-4 text-muted-foreground transition-transform group-open:rotate-90 motion-reduce:transition-none"
            />
            <h2 className="tabular-nums">{`Rejected by the profile check (${rejected.length})`}</h2>
          </summary>
          <ul aria-label="Rejected by the profile check" className="mt-2 grid gap-4 xl:grid-cols-2">
            {rejected.map((p) => (
              <ProspectCard key={p.id} prospect={p} />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
