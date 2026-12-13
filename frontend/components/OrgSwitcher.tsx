"use client";

import { Building2, ChevronsUpDown, Plus } from "lucide-react";
import { useState } from "react";

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { reloadForOrg, setOrgId } from "@/lib/org";
import { resolveOrg, type Organization } from "@/lib/setup";
import { cn } from "@/lib/utils";
import { CreateOrgForm } from "./CreateOrgForm";

/** The first letters of the name's first two words: "Global Records Group" → "GR". */
function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

/**
 * The selected organization in the sidebar: switch to another, or create a new one.
 * `compact` is the narrow header's version: the name's first word on a short trigger.
 */
export function OrgSwitcher({
  orgs,
  currentOrgId,
  compact = false,
}: {
  orgs: Organization[];
  currentOrgId: string | null;
  compact?: boolean;
}) {
  const [creating, setCreating] = useState(false);
  const current = resolveOrg(orgs, currentOrgId);

  function choose(value: string) {
    if (value === currentOrgId) return;
    setOrgId(value);
    // Start afresh: no page, cached route or form state of the old organization may survive.
    reloadForOrg();
  }

  const name = current ? (compact ? current.name.split(/\s+/)[0] : current.name) : null;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={`Switch organization, current: ${current?.name ?? "none"}`}
          className={cn(
            "flex min-w-0 items-center gap-2 rounded-lg border border-border bg-surface text-left outline-none transition hover:bg-surface-2 focus-visible:ring-3 focus-visible:ring-ring/50",
            compact ? "min-h-11 max-w-40 px-2.5 text-xs" : "w-full px-3 py-2.5",
          )}
        >
          {!compact && (
            <span
              aria-hidden
              className="flex size-7 shrink-0 items-center justify-center rounded-md bg-surface-2 text-[11px] font-semibold ring-1 ring-border"
            >
              {current ? initials(current.name) : <Building2 className="size-3.5 text-muted-foreground" />}
            </span>
          )}
          <span className="flex min-w-0 flex-1 flex-col">
            {!compact && <span className="text-[11px] text-muted-foreground">Organization</span>}
            {name ? (
              <span className={cn("truncate font-medium text-foreground", !compact && "text-sm")}>{name}</span>
            ) : (
              <span className={cn("truncate text-muted-foreground", !compact && "text-sm")}>No organization</span>
            )}
          </span>
          <ChevronsUpDown aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-64">
          {orgs.length > 0 ? (
            <>
              <DropdownMenuRadioGroup value={current ? String(current.id) : ""} onValueChange={choose}>
                {orgs.map((org) => (
                  <DropdownMenuRadioItem key={org.id} value={String(org.id)} closeOnClick className="min-h-11">
                    {org.name}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
              <DropdownMenuSeparator />
            </>
          ) : null}
          <DropdownMenuItem className="min-h-11" onClick={() => setCreating(true)}>
            <Plus aria-hidden />
            New organization
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>New organization</DialogTitle>
            <DialogDescription>It opens in Setup, empty, ready for its brands and sponsors.</DialogDescription>
          </DialogHeader>
          <CreateOrgForm onCreated={() => setCreating(false)} />
        </DialogContent>
      </Dialog>
    </>
  );
}
