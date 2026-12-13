"use client";

import { Loader2, Radar } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { useProductionRuns } from "@/lib/production-runs";
import { cn } from "@/lib/utils";
import type { Organization } from "@/lib/setup";
import { WORKSPACES, activeWorkspace } from "@/lib/workspaces";
import { OrgSwitcher } from "./OrgSwitcher";
import { Sidebar, SidebarNav } from "./Sidebar";
import { UrlAnalyzerDrawer } from "./UrlAnalyzerDrawer";

export interface SidebarFrameProps {
  /** Every organization, for the switcher; empty while loading or when the backend is down. */
  orgs: Organization[];
  /** The org cookie value. */
  currentOrgId: string | null;
  /**
   * The Suspense fallback: the nav with nothing current, the Analyzer disabled, no drawer, and
   * no pathname read (that needs a Suspense boundary around it on dynamic routes).
   */
  pending?: boolean;
}

/**
 * The console's frame, on every workspace: the sidebar at 1024px and wider, a header below
 * that. Both hold the organization switcher, the workspaces and the Live URL Analyzer, which
 * open the one drawer.
 */
export function SidebarFrame({ orgs, currentOrgId, pending = false }: SidebarFrameProps) {
  if (pending) {
    return <FrameView orgs={orgs} currentOrgId={currentOrgId} current={null} />;
  }
  return <LiveSidebarFrame orgs={orgs} currentOrgId={currentOrgId} />;
}

/**
 * The frame with the pathname read. The drawer is open for one organization on one page:
 * switching organization or leaving the page closes it and drops its run and result.
 */
function LiveSidebarFrame({ orgs, currentOrgId }: Omit<SidebarFrameProps, "pending">) {
  const pathname = usePathname();
  const scope = `${currentOrgId ?? ""}|${pathname}`;
  const [openScope, setOpenScope] = useState<string | null>(null);
  const { analyzing } = useProductionRuns();
  return (
    <>
      <FrameView
        orgs={orgs}
        currentOrgId={currentOrgId}
        current={activeWorkspace(pathname)}
        live
        busyHref={analyzing ? "/script-to-sponsors" : null}
        onAnalyze={() => setOpenScope(scope)}
      />
      <UrlAnalyzerDrawer
        key={scope}
        open={openScope === scope}
        onOpenChange={(next) => setOpenScope(next ? scope : null)}
      />
    </>
  );
}

function FrameView({
  orgs,
  currentOrgId,
  current,
  live = false,
  busyHref = null,
  onAnalyze,
}: {
  orgs: Organization[];
  currentOrgId: string | null;
  current: string | null;
  /** The real frame: the nav reads the pathname and the run spinner itself. */
  live?: boolean;
  /** The workspace whose pill shows a spinner below 1024px: a script is analyzing. */
  busyHref?: string | null;
  /** Opens the Analyzer drawer; absent in the fallback, where the buttons are disabled. */
  onAnalyze?: () => void;
}) {
  const disabled = onAnalyze === undefined;
  return (
    <>
      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar lg:flex">
        <div className="flex h-16 items-center gap-2.5 px-5">
          <span
            aria-hidden
            className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground"
          >
            <span className="num text-sm font-bold">D</span>
          </span>
          <span className="text-lg font-semibold tracking-tight">Deal OS</span>
        </div>
        <div className="px-3">
          <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} />
        </div>
        {live ? <Sidebar /> : <SidebarNav current={null} />}
        <div className="mt-auto flex flex-col gap-3 p-3">
          <button
            type="button"
            aria-label="Live URL Analyzer"
            disabled={disabled}
            onClick={onAnalyze}
            className="group flex items-center gap-3 rounded-xl border border-primary/30 bg-primary/8 p-3 text-left outline-none transition hover:bg-primary/14 focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
          >
            <span className="relative flex size-8 items-center justify-center rounded-lg bg-primary/20 text-primary">
              <Radar className="size-4" aria-hidden />
              <span
                aria-hidden
                className="absolute -top-0.5 -right-0.5 size-2 animate-pulse-dot rounded-full bg-primary"
              />
            </span>
            <span className="flex flex-col">
              <span className="text-sm font-medium">Live URL Analyzer</span>
              <span className="text-xs text-muted-foreground">Which brands are in a video?</span>
            </span>
          </button>
        </div>
      </aside>

      <header className="sticky top-0 z-30 flex shrink-0 flex-col gap-2 border-b border-border bg-background/85 px-4 py-3 backdrop-blur lg:hidden">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span
              aria-hidden
              className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground"
            >
              <span className="num text-xs font-bold">D</span>
            </span>
            <span className="font-semibold">Deal OS</span>
          </div>
          <div className="flex min-w-0 items-center gap-2">
            <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} compact />
            <button
              type="button"
              aria-label="Open Live URL Analyzer"
              disabled={disabled}
              onClick={onAnalyze}
              className="flex size-11 shrink-0 items-center justify-center rounded-lg bg-primary/15 text-primary outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
            >
              <Radar className="size-4" aria-hidden />
            </button>
          </div>
        </div>
        <nav aria-label="Workspaces" className="-mx-4 flex gap-1 overflow-x-auto px-4">
          {WORKSPACES.map(({ href, label }) => {
            const isCurrent = href === current;
            return (
              <Link
                key={href}
                href={href}
                aria-current={isCurrent ? "page" : undefined}
                className={cn(
                  "flex min-h-11 shrink-0 items-center gap-1.5 rounded-full px-3 text-xs font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                  isCurrent ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
                )}
              >
                {label}
                {href === busyHref && (
                  <Loader2
                    role="img"
                    aria-label="A script is being analyzed"
                    className="size-3.5 animate-spin motion-reduce:animate-none"
                  />
                )}
              </Link>
            );
          })}
        </nav>
      </header>
    </>
  );
}
