"use client";

import { Building2 } from "lucide-react";
import { useId } from "react";

import { Button } from "@/components/ui/button";
import { reloadForOrg, setOrgId } from "@/lib/org";
import type { Organization } from "@/lib/setup";
import { CreateOrgForm } from "./CreateOrgForm";

/**
 * Shown in place of a workspace while no organization is selected: v0's welcome card, centred
 * on the grid floor over the whole console (the sidebar draws nothing on first run).
 */
export function FirstRun({ orgs }: { orgs: Organization[] }) {
  const titleId = useId();
  const existingId = useId();

  function open(org: Organization) {
    setOrgId(String(org.id));
    reloadForOrg();
  }

  return (
    // Cancels `main`'s padding, so the floor and the centred card fill the screen.
    <div className="grid-floor -mx-4 -my-8 flex min-h-dvh items-center justify-center px-4 py-8 md:-mx-8">
      <section
        aria-labelledby={titleId}
        className="flex w-full max-w-md animate-rise flex-col gap-6 rounded-2xl border border-border bg-card p-8"
      >
        <span className="num text-xs tracking-widest text-primary uppercase">Deal OS</span>
        <div className="flex flex-col gap-2">
          <h1 id={titleId} className="text-3xl font-semibold tracking-tight text-balance">
            Create your organization
          </h1>
          <p className="leading-relaxed text-muted-foreground">
            Everything in Deal OS belongs to an organization: its own brands, sponsors and creators. Name yours to set
            it up.
          </p>
        </div>
        <CreateOrgForm />
        {orgs.length > 0 ? (
          <section aria-labelledby={existingId} className="flex flex-col gap-3">
            <h2 id={existingId} className="text-center text-sm text-primary">
              Or open an existing one
            </h2>
            <ul className="flex flex-col gap-2">
              {orgs.map((org) => (
                <li key={org.id}>
                  <Button variant="outline" className="h-10 w-full justify-start gap-3 px-4" onClick={() => open(org)}>
                    <Building2 aria-hidden className="size-4 text-muted-foreground" />
                    {org.name}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </section>
    </div>
  );
}
