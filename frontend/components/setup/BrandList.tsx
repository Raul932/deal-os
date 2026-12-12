import { io } from "next/cache";
import type { ReactNode } from "react";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { ENTITY_KINDS, type Entity } from "@/lib/setup";
import { LoadError } from "../LoadError";
import { DeleteRowButton } from "./DeleteRowButton";
import { ROW, SetupSection } from "./SetupSection";

const kindLabel = (kind: Entity["kind"]) => ENTITY_KINDS.find((k) => k.value === kind)?.label ?? kind;

/** The organization's own brands from `GET /api/entities`. */
export async function BrandList({ before }: { before?: ReactNode } = {}) {
  await io();
  let entities: Entity[];
  try {
    entities = await unwrap(serverApi.GET("/api/entities"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return (
    <SetupSection title="Your brands" count={entities.length} empty="No own brands yet." before={before}>
      {entities.map((e) => (
        <li key={e.id} className={ROW}>
          <div className="min-w-0">
            <p className="truncate font-medium">{e.name}</p>
            <p className="text-sm text-muted-foreground">{kindLabel(e.kind)}</p>
          </div>
          <DeleteRowButton path="/api/entities/{entity_id}" id={e.id} label={e.name} />
        </li>
      ))}
    </SetupSection>
  );
}
