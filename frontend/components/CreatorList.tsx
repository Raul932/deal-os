import { io } from "next/cache";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import { CreatorCard } from "./CreatorCard";
import { GRID } from "./CreatorSkeletons";
import { LoadError } from "./LoadError";

/** The selected organization's creators from `GET /api/creators`, roster first. */
export async function CreatorList() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let creators: CreatorSummary[];
  try {
    creators = await unwrap(serverApi.GET("/api/creators"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  if (creators.length === 0) {
    return (
      <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
        <p className="font-medium">No creators yet</p>
        <p className="mt-1 text-sm text-muted-foreground">
          Add your roster and watchlist in Setup, then they show up here.
        </p>
      </div>
    );
  }

  const roster = creators.filter((c) => c.is_roster);
  const watchlist = creators.filter((c) => !c.is_roster);
  return (
    <div className="flex flex-col gap-10">
      <Section title="Roster" creators={roster} />
      <Section title="Watchlist" creators={watchlist} />
    </div>
  );
}

function Section({ title, creators }: { title: string; creators: CreatorSummary[] }) {
  if (creators.length === 0) return null;
  return (
    <section className="flex flex-col gap-4">
      <div className="flex items-baseline gap-2">
        <h2 className="text-lg font-semibold">{title}</h2>
        <span className="text-muted-foreground tabular-nums">{creators.length}</span>
      </div>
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
