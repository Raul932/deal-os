import { Boxes } from "lucide-react";
import Link from "next/link";

/** The Placements part of a Vault with no published slot: where slots come from. */
export function NoPlacements() {
  return (
    <div className="flex flex-col items-start gap-3 rounded-xl border border-border bg-card p-6">
      <p className="flex items-center gap-2 font-medium">
        <Boxes aria-hidden className="size-5 text-muted-foreground" />
        No published slots yet
      </p>
      <p className="text-sm text-muted-foreground">
        Approve slots in a production&apos;s analysis and publish them to fill the Vault.
      </p>
      <Link
        href="/script-to-sponsors"
        className="inline-flex min-h-11 items-center text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        Go to Script-to-Sponsors
      </Link>
    </div>
  );
}
