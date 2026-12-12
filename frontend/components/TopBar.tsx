"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { ScanSearch } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Organization } from "@/lib/setup";
import { OrgSwitcher } from "./OrgSwitcher";
import { UrlAnalyzerDrawer } from "./UrlAnalyzerDrawer";

export interface TopBarProps {
  /** Every organization, for the switcher; empty while loading or when the backend is down. */
  orgs: Organization[];
  /** The org cookie value. */
  currentOrgId: string | null;
  /** The Suspense fallback shows the bar without the analyzer: only the real bar owns the drawer. */
  analyzerDisabled?: boolean;
}

/**
 * The console's top bar, on every workspace. It owns the Live URL Analyzer drawer. The
 * drawer is open for one organization on one page: switching organization or leaving the
 * page closes it and drops its run and result.
 */
export function TopBar({ orgs, currentOrgId, analyzerDisabled = false }: TopBarProps) {
  const pathname = usePathname();
  const scope = `${currentOrgId ?? ""}|${pathname}`;
  const [openScope, setOpenScope] = useState<string | null>(null);
  const analyzerOpen = openScope === scope;
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border px-6">
      <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} />
      <Button className="min-h-11 px-4" disabled={analyzerDisabled} onClick={() => setOpenScope(scope)}>
        <ScanSearch aria-hidden />
        Live URL Analyzer
      </Button>
      {!analyzerDisabled && (
        <UrlAnalyzerDrawer
          key={scope}
          open={analyzerOpen}
          onOpenChange={(next) => setOpenScope(next ? scope : null)}
        />
      )}
    </header>
  );
}
