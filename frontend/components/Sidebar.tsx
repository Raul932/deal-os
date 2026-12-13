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
 * The nav itself. `current` is null while the pathname streams in: the sidebar frame's
 * Suspense fallback renders `<SidebarNav current={null} />`, because on a dynamic route such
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
    <nav aria-label="Workspaces" className="mt-6 flex flex-col gap-0.5 px-3">
      <p className="num px-3 pb-2 text-[11px] tracking-widest text-muted-foreground uppercase">
        Workspaces
      </p>
      {WORKSPACES.map(({ href, label, icon: Icon }) => {
        const isCurrent = href === current;
        return (
          <Link
            key={href}
            href={href}
            aria-current={isCurrent ? "page" : undefined}
            className={cn(
              "relative flex min-h-11 items-center gap-3 rounded-lg px-3 py-2 text-sm outline-none transition focus-visible:ring-3 focus-visible:ring-ring/50",
              isCurrent
                ? "bg-sidebar-accent text-sidebar-accent-foreground"
                : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-foreground",
            )}
          >
            {isCurrent && (
              <span
                aria-hidden
                className="absolute top-2 bottom-2 left-0 w-0.5 rounded-full bg-primary"
              />
            )}
            <Icon aria-hidden className="size-4" />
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
