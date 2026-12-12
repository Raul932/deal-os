import Link from "next/link";
import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { Prospect, ProspectFilter } from "@/lib/prospects";
import { cn } from "@/lib/utils";
import { DiscoverButton } from "./DiscoverButton";
import { ProspectCard } from "./ProspectCard";

const FILTER_HREF: Record<ProspectFilter, string> = {
  all: "/radar?tab=future-stars",
  confirmed: "/radar?tab=future-stars&filter=confirmed",
  shortlisted: "/radar?tab=future-stars&filter=shortlisted",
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

  const visible = prospects.filter((p) => p.status !== "dismissed");
  const shortlisted = visible.filter((p) => p.status === "shortlisted");
  const confirmed = visible.filter((p) => p.check?.verdict === "confirmed");
  const shown = filter === "shortlisted" ? shortlisted : filter === "confirmed" ? confirmed : visible;
  const counts: Record<ProspectFilter, number> = {
    all: visible.length,
    confirmed: confirmed.length,
    shortlisted: shortlisted.length,
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex max-w-2xl flex-col gap-2">
          <p className="text-sm">
            New Romanian creators from TikTok and YouTube searches, not on your roster or watchlist.
          </p>
          <p className="text-sm text-muted-foreground">Ranking and brand-safety check: coming next.</p>
          <nav aria-label="Filter prospects" className="flex gap-1">
            {(["all", "shortlisted"] as const).map((key) => (
              <Link
                key={key}
                href={FILTER_HREF[key]}
                aria-current={filter === key ? "page" : undefined}
                className={cn(
                  "inline-flex min-h-11 items-center rounded-lg px-3 text-sm tabular-nums",
                  filter === key
                    ? "bg-secondary font-medium text-secondary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {`${key === "all" ? "All" : "Shortlisted"} (${counts[key]})`}
              </Link>
            ))}
          </nav>
        </div>
        <DiscoverButton />
      </div>
      {shown.length === 0 ? (
        <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
          <p className="font-medium">
            {filter === "shortlisted" ? "No one shortlisted yet." : "No prospects yet."}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            {filter === "shortlisted"
              ? "Shortlist a prospect to keep the ones to contact first here."
              : "Run Discover to search TikTok and YouTube."}
          </p>
        </div>
      ) : (
        <ul aria-label="Prospects" className="grid gap-4 xl:grid-cols-2">
          {shown.map((p) => (
            <ProspectCard key={p.id} prospect={p} />
          ))}
        </ul>
      )}
    </div>
  );
}
