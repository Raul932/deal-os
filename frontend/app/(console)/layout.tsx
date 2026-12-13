import { Suspense } from "react";
import { ConsoleTopBar } from "@/components/ConsoleTopBar";
import { OrgGate } from "@/components/OrgGate";
import { RunNotice } from "@/components/production/RunNotice";
import { Sidebar, SidebarNav } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";
import { ProductionRunsProvider } from "@/lib/production-runs";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
    // The organization's script runs, known on every page: the sidebar's spinner and the message.
    <ProductionRunsProvider>
      <div className="flex h-dvh">
        {/* usePathname() is runtime data on dynamic routes: the highlight streams in. */}
        <Suspense fallback={<SidebarNav current={null} />}>
          <Sidebar />
        </Suspense>
        <div className="flex min-w-0 flex-1 flex-col">
          {/* The org name comes from GET /api/orgs and the request's cookie, so it streams in. */}
          <Suspense fallback={<TopBar orgs={[]} currentOrgId={null} analyzerDisabled />}>
            <ConsoleTopBar />
          </Suspense>
          {/* relative: absolutely positioned children (sr-only texts) stay inside the scroll area
              instead of making the whole page taller than the window. */}
          <main className="relative flex-1 overflow-y-auto px-8 py-8">
            {/* No org selected, or one that is gone: the first-run screen replaces the workspace. */}
            <Suspense fallback={null}>
              <OrgGate>{children}</OrgGate>
            </Suspense>
          </main>
        </div>
      </div>
      {/* Reads the pathname to skip the open production's message: its own boundary. */}
      <Suspense fallback={null}>
        <RunNotice />
      </Suspense>
    </ProductionRunsProvider>
  );
}
