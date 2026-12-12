import { io } from "next/cache";

import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import type { Entity } from "@/lib/setup";
import { ScriptIntake } from "./ScriptIntake";

/** The intake with the organization's own brands and roster creators, read per request. */
export async function ScriptIntakeLoader() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let entities: Entity[];
  let roster: CreatorSummary[];
  try {
    [entities, roster] = await Promise.all([
      unwrap(serverApi.GET("/api/entities")),
      unwrap(serverApi.GET("/api/creators", { params: { query: { is_roster: true } } })),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return <ScriptIntake entities={entities} roster={roster} />;
}
