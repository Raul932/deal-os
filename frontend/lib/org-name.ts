import type { components } from "./types";

type Organization = components["schemas"]["Organization"];

/** The name of the organization whose id matches `orgId` (the cookie value), or null. */
export function orgNameFor(orgs: Organization[], orgId: string | null): string | null {
  if (!orgId) return null;
  return orgs.find((o) => String(o.id) === orgId)?.name ?? null;
}
