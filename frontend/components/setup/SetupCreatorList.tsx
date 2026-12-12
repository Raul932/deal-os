import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { CreatorSummary, Entity } from "@/lib/setup";
import { LoadError } from "../LoadError";
import { SetupCreators } from "./SetupCreators";

/** The organization's creators from `GET /api/creators`, with the own brands for the add form. */
export async function SetupCreatorList() {
  await io();
  let creators: CreatorSummary[];
  let entities: Entity[];
  try {
    [creators, entities] = await Promise.all([
      unwrap(serverApi.GET("/api/creators")),
      unwrap(serverApi.GET("/api/entities")),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return <SetupCreators initial={creators} entities={entities} />;
}
