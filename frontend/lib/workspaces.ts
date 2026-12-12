import {
  Boxes,
  Handshake,
  Radar,
  ScrollText,
  Users,
  type LucideIcon,
} from "lucide-react";

export type WorkspaceHref =
  | "/deal-room"
  | "/radar"
  | "/script-to-sponsors"
  | "/vault"
  | "/creators";

export interface Workspace {
  href: WorkspaceHref;
  label: string;
  icon: LucideIcon;
}

export const WORKSPACES: readonly Workspace[] = [
  { href: "/deal-room", label: "Deal Room", icon: Handshake },
  { href: "/radar", label: "Market Radar", icon: Radar },
  { href: "/script-to-sponsors", label: "Script-to-Sponsors", icon: ScrollText },
  { href: "/vault", label: "Inventory Vault", icon: Boxes },
  { href: "/creators", label: "Creators", icon: Users },
];

/** The workspace a pathname belongs to: an exact match or a nested route under it. */
export function activeWorkspace(pathname: string): WorkspaceHref | null {
  const match = WORKSPACES.find(
    (w) => pathname === w.href || pathname.startsWith(`${w.href}/`),
  );
  return match ? match.href : null;
}
