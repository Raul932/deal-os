"use client";

import { Building2 } from "lucide-react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { setOrgId } from "@/lib/org";
import type { Organization } from "@/lib/setup";
import { CreateOrgForm } from "./CreateOrgForm";

/** Shown in place of a workspace while no organization is selected. */
export function FirstRun({ orgs }: { orgs: Organization[] }) {
  const router = useRouter();

  function open(org: Organization) {
    setOrgId(String(org.id));
    router.refresh();
  }

  return (
    <section className="flex max-w-xl flex-col gap-8">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Create your organization</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Everything in Deal OS belongs to an organization: its own brands, sponsors and
          creators. Name yours to set it up.
        </p>
      </header>
      <CreateOrgForm />
      {orgs.length > 0 ? (
        <section className="flex flex-col gap-3 border-t border-border pt-6">
          <h2 className="text-sm font-medium text-muted-foreground">Or open an existing one</h2>
          <ul className="flex flex-col gap-2">
            {orgs.map((org) => (
              <li key={org.id}>
                <Button
                  variant="outline"
                  className="min-h-11 w-full justify-start gap-3 px-4"
                  onClick={() => open(org)}
                >
                  <Building2 aria-hidden className="size-4 text-muted-foreground" />
                  {org.name}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </section>
  );
}
