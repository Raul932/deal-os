import { io } from "next/cache";
import { ApiError, BackendUnreachableError, unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { getServerOrgId } from "@/lib/org.server";
import { orgNameFor } from "@/lib/org-name";
import { TopBar } from "./TopBar";

/** The top bar with the selected organization's name from `GET /api/orgs`. */
export async function ConsoleTopBar() {
  const orgId = await getServerOrgId();
  // The backend call is request-time IO (and openapi-fetch uses Math.random): keep it out
  // of the prerendered shell.
  await io();
  // Backend down or answering 5xx: the console still renders; the bar just has no org name.
  // Anything else (4xx, bugs in the client middleware) is a real fault: let it surface.
  const orgs = await unwrap(serverApi.GET("/api/orgs")).catch((error: unknown) => {
    if (
      error instanceof BackendUnreachableError ||
      (error instanceof ApiError && error.status >= 500)
    ) {
      console.error("GET /api/orgs failed, rendering without an organization name", error);
      return [];
    }
    throw error;
  });
  return <TopBar orgName={orgNameFor(orgs, orgId)} />;
}
