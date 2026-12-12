import { io } from "next/cache";
import { unwrap } from "@/lib/api";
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
  // Backend down or erroring: the console still renders; the bar just has no org name.
  const orgs = await unwrap(serverApi.GET("/api/orgs")).catch(() => []);
  return <TopBar orgName={orgNameFor(orgs, orgId)} />;
}
