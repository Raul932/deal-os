import "server-only";

import { cookies } from "next/headers";

import { ORG_COOKIE } from "./org";

/** The selected organization for the current request, read from its cookie. */
export async function getServerOrgId(): Promise<string | null> {
  // Next decodes cookie values, so this is the plain ID that `setOrgId` stored.
  const value = (await cookies()).get(ORG_COOKIE)?.value;
  return value ? value : null;
}
