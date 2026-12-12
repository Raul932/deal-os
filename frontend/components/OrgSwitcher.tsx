"use client";

import { Building2, ChevronsUpDown, Plus } from "lucide-react";
import { useRouter } from "next/navigation";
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
import { setOrgId } from "@/lib/org";
import { resolveOrg, type Organization } from "@/lib/setup";
import { CreateOrgForm } from "./CreateOrgForm";

/** The selected organization in the top bar: switch to another, or create a new one. */
export function OrgSwitcher({ orgs, currentOrgId }: { orgs: Organization[]; currentOrgId: string | null }) {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const current = resolveOrg(orgs, currentOrgId);

  function choose(value: string) {
    if (value === currentOrgId) return;
    setOrgId(value);
    // Server components read the cookie: re-render them for the new organization.
    router.refresh();
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={`Switch organization, current: ${current?.name ?? "none"}`}
          className="inline-flex min-h-11 max-w-72 items-center gap-2 rounded-lg px-3 text-sm font-medium outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <Building2 aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          {current ? (
            <span className="truncate text-foreground">{current.name}</span>
          ) : (
            <span className="text-muted-foreground">No organization</span>
          )}
          <ChevronsUpDown aria-hidden className="size-4 shrink-0 text-muted-foreground" />
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-64">
          {orgs.length > 0 ? (
            <>
              <DropdownMenuRadioGroup value={current ? String(current.id) : ""} onValueChange={choose}>
                {orgs.map((org) => (
                  <DropdownMenuRadioItem key={org.id} value={String(org.id)} className="min-h-11">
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
