/**
 * The selected organization, stored in a cookie so that both browser code and server
 * components can read it. Browser-safe: server code reads it through `lib/org.server.ts`.
 */

export const ORG_COOKIE = "deal_os_org";

const ONE_YEAR_SECONDS = 60 * 60 * 24 * 365;

/** The selected organization, or null when none is selected or when not in a browser. */
export function getOrgId(): string | null {
  if (typeof document === "undefined") return null;
  const prefix = `${ORG_COOKIE}=`;
  for (const part of document.cookie.split(";")) {
    const cookie = part.trim();
    if (cookie.startsWith(prefix)) {
      const value = decodeURIComponent(cookie.slice(prefix.length));
      return value === "" ? null : value;
    }
  }
  return null;
}

/** Select an organization, or clear the selection with null. */
export function setOrgId(orgId: string | null): void {
  const attributes = "Path=/; SameSite=Lax";
  document.cookie =
    orgId === null
      ? `${ORG_COOKIE}=; ${attributes}; Max-Age=0`
      : `${ORG_COOKIE}=${encodeURIComponent(orgId)}; ${attributes}; Max-Age=${ONE_YEAR_SECONDS}`;
}

/**
 * Load the app afresh after the selected organization changed. A soft `router.refresh()`
 * would keep client state and the cached pages kept for back/forward, which still hold the
 * previous organization's data. Pass a path to land there instead of reloading in place.
 */
export function reloadForOrg(path?: string): void {
  if (path) window.location.assign(path);
  else window.location.reload();
}
