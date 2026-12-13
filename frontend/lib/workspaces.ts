import {
  Archive,
  Clapperboard,
  Handshake,
  Radio,
  Settings2,
  Users,
  type LucideIcon,
} from "lucide-react";

export type WorkspaceHref =
  | "/deal-room"
  | "/radar"
  | "/script-to-sponsors"
  | "/vault"
  | "/creators"
  | "/setup";

export interface Workspace {
  href: WorkspaceHref;
  label: string;
  icon: LucideIcon;
}

export const WORKSPACES: readonly Workspace[] = [
  { href: "/deal-room", label: "Deal Room", icon: Handshake },
  { href: "/radar", label: "Market Radar", icon: Radio },
  { href: "/script-to-sponsors", label: "Script-to-Sponsors", icon: Clapperboard },
  { href: "/vault", label: "Inventory Vault", icon: Archive },
  { href: "/creators", label: "Creators", icon: Users },
  { href: "/setup", label: "Setup", icon: Settings2 },
];

/** Routes outside a workspace's own path that belong to it: an offer is opened from the Deal Room. */
const BELONGS_TO: readonly { prefix: string; href: WorkspaceHref }[] = [{ prefix: "/offers", href: "/deal-room" }];

function under(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/** The workspace a pathname belongs to: an exact match or a nested route under it. */
export function activeWorkspace(pathname: string): WorkspaceHref | null {
  const owner = BELONGS_TO.find((b) => under(pathname, b.prefix));
  if (owner) return owner.href;
  const match = WORKSPACES.find((w) => under(pathname, w.href));
  return match ? match.href : null;
}
