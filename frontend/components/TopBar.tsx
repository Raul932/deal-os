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

const BUTTON = "min-h-11 px-4";

/**
 * The console's top bar, on every workspace. The Suspense fallback shows it with
 * `analyzerDisabled`, which renders no drawer and does not read the pathname (that needs a
 * Suspense boundary around it).
 */
export function TopBar({ orgs, currentOrgId, analyzerDisabled = false }: TopBarProps) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border px-6">
      <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} />
      {analyzerDisabled ? (
        <Button className={BUTTON} disabled>
          <ScanSearch aria-hidden />
          Live URL Analyzer
        </Button>
      ) : (
        <AnalyzerEntry currentOrgId={currentOrgId} />
      )}
    </header>
  );
}

/**
 * The Live URL Analyzer button and its drawer. The drawer is open for one organization on
 * one page: switching organization or leaving the page closes it and drops its run and result.
 */
function AnalyzerEntry({ currentOrgId }: { currentOrgId: string | null }) {
  const pathname = usePathname();
  const scope = `${currentOrgId ?? ""}|${pathname}`;
  const [openScope, setOpenScope] = useState<string | null>(null);
  return (
    <>
      <Button className={BUTTON} onClick={() => setOpenScope(scope)}>
        <ScanSearch aria-hidden />
        Live URL Analyzer
      </Button>
      <UrlAnalyzerDrawer
        key={scope}
        open={openScope === scope}
        onOpenChange={(next) => setOpenScope(next ? scope : null)}
      />
    </>
  );
}
