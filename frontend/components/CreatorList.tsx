import Link from "next/link";
import { io } from "next/cache";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { agencies, filterCreators, filterNotes, parseFilters, sortCreators } from "@/lib/creator-filters";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import { CreatorCard } from "./CreatorCard";
import { CreatorFilters } from "./CreatorFilters";
import { GRID } from "./CreatorSkeletons";
import { LoadError } from "./LoadError";
import { SetupEmptyState } from "./SetupEmptyState";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/**
 * The selected organization's creators from `GET /api/creators`, roster first, narrowed and
 * ordered by the filters in the URL (#131 Part D). The Roster and Market creators sections stay;
 * a section with no match is hidden.
 */
export async function CreatorList({ searchParams }: { searchParams: SearchParams }) {
  // Request-time IO (cookie, backend, the URL): keep it out of the prerendered shell.
  await io();
  let creators: CreatorSummary[];
  try {
    creators = await unwrap(serverApi.GET("/api/creators"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  if (creators.length === 0) {
    return (
      <SetupEmptyState
        title="No creators yet"
        body="Add your roster and market creators in Setup, then they show up here."
      />
    );
  }

  const filters = parseFilters(await searchParams);
  const shown = sortCreators(filterCreators(creators, filters), filters.sort);
  const roster = shown.filter((c) => c.is_roster);
  const watchlist = shown.filter((c) => !c.is_roster);
  return (
    <div className="flex flex-col gap-8">
      <CreatorFilters
        filters={filters}
        agencies={agencies(creators)}
        shown={shown.length}
        total={creators.length}
        notes={filterNotes(creators, filters)}
      />
      {shown.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-border px-4 py-10 text-center">
          <p className="font-medium">No creator matches</p>
          <p className="text-sm text-muted-foreground">Try another name or fewer filters.</p>
          <Link
            href="/creators"
            className="inline-flex h-9 items-center rounded-lg border border-border bg-background px-3 text-sm font-medium hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            Clear filters
          </Link>
        </div>
      ) : (
        <div className="flex flex-col gap-10">
          <Section title="Roster" creators={roster} />
          <Section
            title="Market creators"
            note="Outside creators we follow to see which brands are buying."
            creators={watchlist}
          />
        </div>
      )}
    </div>
  );
}

function Section({
  title,
  note,
  creators,
}: {
  title: string;
  note?: string;
  creators: CreatorSummary[];
}) {
  if (creators.length === 0) return null;
  return (
    <section className="flex flex-col gap-4">
      <div className="flex items-baseline gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        <span className="text-muted-foreground tabular-nums">{creators.length}</span>
      </div>
      {note && <p className="-mt-2 text-sm text-muted-foreground">{note}</p>}
      <ul className={GRID}>
        {creators.map((c) => (
          <li key={c.id} className="grid">
            <CreatorCard creator={c} />
          </li>
        ))}
      </ul>
    </section>
  );
}
