import { Suspense } from "react";
import { ConsoleSidebar } from "@/components/ConsoleSidebar";
import { OrgGate } from "@/components/OrgGate";
import { RunNotice } from "@/components/production/RunNotice";
import { SidebarFrame } from "@/components/SidebarFrame";
import { ProductionRunsProvider } from "@/lib/production-runs";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
    // The organization's script runs, known on every page: the sidebar's spinner and the message.
    <ProductionRunsProvider>
      <div className="flex h-dvh flex-col lg:flex-row">
        {/* The org name comes from GET /api/orgs and the request's cookie, and usePathname() is
            runtime data on dynamic routes: the sidebar streams in. */}
        <Suspense fallback={<SidebarFrame orgs={[]} currentOrgId={null} pending />}>
          <ConsoleSidebar />
        </Suspense>
        <main className="min-w-0 flex-1 overflow-y-auto px-4 py-8 md:px-8">
          {/* No org selected, or one that is gone: the first-run screen replaces the workspace. */}
          <Suspense fallback={null}>
            <OrgGate>{children}</OrgGate>
          </Suspense>
        </main>
      </div>
      {/* Reads the pathname to skip the open production's message: its own boundary. */}
      <Suspense fallback={null}>
        <RunNotice />
      </Suspense>
    </ProductionRunsProvider>
  );
}
