"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "cn";
import { WORKSPACES, activeWorkspace } from "@/lib/workspaces";

/** The workspace nav with the current route highlighted. */
export function Sidebar() {
  return <SidebarNav current={activeWorkspace(usePathname())} />;
}

/**
 * The nav itself. `current` is null while the pathname streams in: the layout renders
 * `<SidebarNav current={null} />` as the Suspense fallback, because on a dynamic route such
 * as /creators/[id] the pathname is runtime data.
 */
export function SidebarNav({ current }: { current: string | null }) {
  return (
    <nav
      aria-label="Workspaces"
      className="flex h-full w-60 shrink-0 flex-col gap-1 border-r border-sidebar-border bg-sidebar px-3 pb-4"
    >
      <p className="mb-3 flex h-16 items-center px-3 text-base font-semibold tracking-tight text-sidebar-foreground">
        Deal OS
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
          </Link>
        );
      })}
    </nav>
  );
}
