import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { getServerOrgId } from "@/lib/org.server";
import { orgNameFor } from "@/lib/org-name";
import { TopBar } from "./TopBar";

/** The top bar with the selected organization's name from `GET /api/orgs`. */
export async function ConsoleTopBar() {
  // Read the cookie first: it makes this render dynamic, so the fetch below is not prerendered.
  const orgId = await getServerOrgId();
  const orgs = await unwrap(serverApi.GET("/api/orgs"));
  return <TopBar orgName={orgNameFor(orgs, orgId)} />;
}
