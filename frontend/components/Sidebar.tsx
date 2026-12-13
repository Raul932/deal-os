"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "cn";
import { useProductionRuns } from "@/lib/production-runs";
import { WORKSPACES, activeWorkspace } from "@/lib/workspaces";

/** The workspace nav with the current route highlighted, and a spinner on Script-to-Sponsors
 * while a script of the organization analyzes. */
export function Sidebar() {
  const { analyzing } = useProductionRuns();
  return (
    <SidebarNav
      current={activeWorkspace(usePathname())}
      busyHref={analyzing ? "/script-to-sponsors" : null}
    />
  );
}

/**
 * The nav itself. `current` is null while the pathname streams in: the layout renders
 * `<SidebarNav current={null} />` as the Suspense fallback, because on a dynamic route such
 * as /creators/[id] the pathname is runtime data.
 */
export function SidebarNav({
  current,
  busyHref = null,
}: {
  current: string | null;
  /** The workspace that shows a spinner: a run is going there. */
  busyHref?: string | null;
}) {
  return (
    <nav
      aria-label="Workspaces"
      className="flex h-full w-60 shrink-0 flex-col gap-1 border-r border-sidebar-border bg-sidebar px-3 pb-4"
    >
      <p className="mb-3 flex h-16 items-center px-3 text-base font-semibold tracking-tight text-sidebar-foreground">
        DealSeek
      </p>
      {WORKSPACES.map(({ href, label, icon: Icon }) => {
        const isCurrent = href === current;
        return (
          <Link
            key={href}
            href={href}
            aria-current={isCurrent ? "page" : undefined}
            className={cn(
              "flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
              isCurrent
                ? "bg-sidebar-accent text-sidebar-foreground"
                : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
            )}
          >
            <Icon
              aria-hidden
              className={cn("size-4", isCurrent && "text-sidebar-primary")}
            />
            {label}
            {href === busyHref && (
              <Loader2
                role="img"
                aria-label="A script is being analyzed"
                className="ml-auto size-4 animate-spin text-muted-foreground motion-reduce:animate-none"
              />
            )}
          </Link>
        );
      })}
    </nav>
  );
}
