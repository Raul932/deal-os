import { Sidebar } from "@/components/Sidebar";
import { TopBar } from "@/components/TopBar";

export default function ConsoleLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex h-dvh">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Org name waits on GET /api/orgs (backend); never show a mock org as live. */}
        <TopBar orgName={null} />
        <main className="flex-1 overflow-y-auto px-8 py-8">{children}</main>
      </div>
    </div>
  );
}
