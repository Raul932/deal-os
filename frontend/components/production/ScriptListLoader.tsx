import { io } from "next/cache";

import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { ProductionSummary } from "@/lib/script-runs";
import { ScriptList } from "./ScriptList";

/** "Your scripts" with the organization's scripts as the server reads them, per request. */
export async function ScriptListLoader() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let initial: ProductionSummary[];
  try {
    initial = await unwrap(serverApi.GET("/api/productions"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return <ScriptList initial={initial} />;
}
