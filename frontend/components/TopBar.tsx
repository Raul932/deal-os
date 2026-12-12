"use client";

import { ScanSearch } from "lucide-react";
import { Button } from "@/components/ui/button";

export interface TopBarProps {
  orgName: string | null;
  /** Opens the Live URL Analyzer drawer (wired in #43). */
  onAnalyzeUrl?: () => void;
}

export function TopBar({ orgName, onAnalyzeUrl }: TopBarProps) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-border px-6">
      {orgName ? (
        <p className="text-sm font-medium text-foreground">{orgName}</p>
      ) : (
        <p className="text-sm text-muted-foreground">No organization</p>
      )}
      <Button className="min-h-11 px-4" onClick={onAnalyzeUrl}>
        <ScanSearch aria-hidden />
        Live URL Analyzer
      </Button>
    </header>
  );
}
