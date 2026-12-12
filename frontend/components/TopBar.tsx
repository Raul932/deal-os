"use client";

import { ScanSearch } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Organization } from "@/lib/setup";
import { OrgSwitcher } from "./OrgSwitcher";

export interface TopBarProps {
  /** Every organization, for the switcher; empty while loading or when the backend is down. */
  orgs: Organization[];
  /** The org cookie value. */
  currentOrgId: string | null;
  /** Opens the Live URL Analyzer drawer (wired in #43). */
  onAnalyzeUrl?: () => void;
}

export function TopBar({ orgs, currentOrgId, onAnalyzeUrl }: TopBarProps) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border px-6">
      <OrgSwitcher orgs={orgs} currentOrgId={currentOrgId} />
      <Button className="min-h-11 px-4" onClick={onAnalyzeUrl}>
        <ScanSearch aria-hidden />
        Live URL Analyzer
      </Button>
    </header>
  );
}
