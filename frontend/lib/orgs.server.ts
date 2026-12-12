import "server-only";

import { cache } from "react";

import { unwrap } from "./api";
import { serverApi } from "./api.server";
import type { Organization } from "./setup";

/**
 * Every organization, from `GET /api/orgs`, once per request: the org gate and the top bar
 * share the call. Throws `ApiError` or `BackendUnreachableError`; callers decide.
 */
export const getServerOrgs = cache(
  async (): Promise<Organization[]> => unwrap(serverApi.GET("/api/orgs")),
);
