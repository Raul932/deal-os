/**
 * The browser's calls that change a production (#116): its details, its budget and its cast
 * (`PATCH`), and a new analysis run. A change of type or cast starts a run on the server.
 */
import { api, unwrap } from "./api";
import type { components } from "./types";

export type ProductionUpdate = components["schemas"]["ProductionUpdate"];
export type ProductionRun = components["schemas"]["ProductionRun"];

export function updateProduction(productionId: number, body: ProductionUpdate) {
  return unwrap(
    api.PATCH("/api/productions/{production_id}", { params: { path: { production_id: productionId } }, body }),
  );
}

export function analyzeProduction(productionId: number): Promise<ProductionRun> {
  return unwrap(
    api.POST("/api/productions/{production_id}/analyze", { params: { path: { production_id: productionId } } }),
  );
}
