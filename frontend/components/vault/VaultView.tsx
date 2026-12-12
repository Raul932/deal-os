import { Boxes } from "lucide-react";
import { io } from "next/cache";
import Link from "next/link";

import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { VaultOverview } from "@/lib/vault";
import { VaultBoard } from "./VaultBoard";

/** The organization's Vault from `GET /api/vault/overview`: totals, slots and their deals. */
export async function VaultView() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let overview: VaultOverview;
  try {
    overview = await unwrap(serverApi.GET("/api/vault/overview"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  if (overview.slots.length === 0) {
    return (
      <div className="flex max-w-xl flex-col items-start gap-3 rounded-xl border border-border bg-card p-6">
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

  return <VaultBoard overview={overview} />;
}
