import { Suspense } from "react";
import { ConsoleTopBar } from "@/components/ConsoleTopBar";
import { OrgGate } from "@/components/OrgGate";
import { Sidebar, SidebarNav } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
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
        <main className="flex-1 overflow-y-auto px-8 py-8">
          {/* No org selected, or one that is gone: the first-run screen replaces the workspace. */}
          <Suspense fallback={null}>
            <OrgGate>{children}</OrgGate>
          </Suspense>
        </main>
      </div>
    </div>
  );
}
