import { api, unwrap } from "./api";
import { getOrgId, setOrgId } from "./org";
import type { components } from "./types";

export type Organization = components["schemas"]["Organization"];

/**
 * The organization this browser works in: the saved one if it still exists, otherwise the
 * first from `GET /api/orgs`. Saves the choice in the org cookie so every request carries it.
 * `fetch` is injectable for tests.
 */
export async function selectOrg(
  fetch?: (input: Request) => Promise<Response>,
): Promise<Organization | null> {
  const orgs = await unwrap(api.GET("/api/orgs", fetch ? { fetch } : {}));
  const saved = getOrgId();
  const org = orgs.find((o) => String(o.id) === saved) ?? orgs[0] ?? null;
  setOrgId(org ? String(org.id) : null);
  return org;
}
