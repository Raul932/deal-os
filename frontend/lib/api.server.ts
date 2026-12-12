import "server-only";

import { createApi } from "./api";
import { getServerOrgId } from "./org.server";

/** The server-component client: organization from the request's `deal_os_org` cookie. */
export const serverApi = createApi(getServerOrgId);
