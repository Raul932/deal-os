import { io } from "next/cache";
import type { ReactNode } from "react";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import { LoadError } from "./LoadError";
import { SetupEmptyState } from "./SetupEmptyState";

/** Shows the Deal Room's content only once the organization has creators to match. */
export async function DealRoomGate({ children }: { children: ReactNode }) {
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
        body="Add your roster in Setup to run a brief against it."
      />
    );
  }
  return children;
}
