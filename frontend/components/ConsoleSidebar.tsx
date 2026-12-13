import { io } from "next/cache";
import { ApiError, BackendUnreachableError } from "@/lib/api";
import { getServerOrgId } from "@/lib/org.server";
import { getServerOrgs } from "@/lib/orgs.server";
import { SidebarFrame } from "./SidebarFrame";

/** The sidebar frame with the organizations from `GET /api/orgs` and the selected one. */
export async function ConsoleSidebar() {
  const orgId = await getServerOrgId();
  // The backend call is request-time IO (and openapi-fetch uses Math.random): keep it out
  // of the prerendered shell.
  await io();
  // Backend down or answering 5xx: the console still renders; the switcher just has no org
  // name. Anything else (4xx, bugs in the client middleware) is a real fault: let it surface.
  const orgs = await getServerOrgs().catch((error: unknown) => {
    if (
      error instanceof BackendUnreachableError ||
      (error instanceof ApiError && error.status >= 500)
    ) {
      console.error("GET /api/orgs failed, rendering without an organization name", error);
      return [];
    }
    throw error;
  });
  return <SidebarFrame orgs={orgs} currentOrgId={orgId} />;
}
