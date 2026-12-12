import { io } from "next/cache";
import type { ReactNode } from "react";

import { ApiError, BackendUnreachableError } from "@/lib/api";
import { loadErrorMessage } from "@/lib/creators";
import { getServerOrgId } from "@/lib/org.server";
import { getServerOrgs } from "@/lib/orgs.server";
import { resolveOrg, type Organization } from "@/lib/setup";
import { FirstRun } from "./FirstRun";
import { LoadError } from "./LoadError";

/**
 * Shows a workspace only when the org cookie names an organization that exists; otherwise
 * the first-run screen. A missing org would send no `X-Org-Id`, and every workspace would 400.
 */
export async function OrgGate({ children }: { children: ReactNode }) {
  // The cookie and the backend call are request-time IO: keep them out of the static shell.
  await io();
  const cookieId = await getServerOrgId();
  let orgs: Organization[];
  try {
    orgs = await getServerOrgs();
  } catch (error) {
    if (
      error instanceof BackendUnreachableError ||
      (error instanceof ApiError && error.status >= 500)
    ) {
      return <LoadError message={loadErrorMessage(error)} />;
    }
    throw error;
  }
  if (resolveOrg(orgs, cookieId)) return children;
  return <FirstRun orgs={orgs} />;
}
