"use client";

import { useState } from "react";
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
}

/**
 * The console's top bar, on every workspace. It owns the Live URL Analyzer drawer, which
 * stays mounted while closed so a run and its result survive closing it.
 */
export function TopBar({ orgs, currentOrgId }: TopBarProps) {
  const [analyzerOpen, setAnalyzerOpen] = useState(false);
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border px-6">
      <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} />
      <Button className="min-h-11 px-4" onClick={() => setAnalyzerOpen(true)}>
        <ScanSearch aria-hidden />
        Live URL Analyzer
      </Button>
      <UrlAnalyzerDrawer open={analyzerOpen} onOpenChange={setAnalyzerOpen} />
    </header>
  );
}
