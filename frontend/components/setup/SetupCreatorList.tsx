import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import { LoadError } from "../LoadError";
import { ROW, SetupSection } from "./SetupSection";

/** The organization's creators from `GET /api/creators`, read-only (adding comes in #54). */
export async function SetupCreatorList() {
  await io();
  let creators: CreatorSummary[];
  try {
    creators = await unwrap(serverApi.GET("/api/creators"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return (
    <SetupSection
      title="Creators"
      count={creators.length}
      empty="No creators yet. Adding creators comes next."
    >
      {creators.map((c) => (
        <li key={c.id} className={ROW}>
          <p className="truncate font-medium">{c.name}</p>
          <span className="text-sm text-muted-foreground">{c.is_roster ? "Roster" : "Watchlist"}</span>
        </li>
      ))}
    </SetupSection>
  );
}
