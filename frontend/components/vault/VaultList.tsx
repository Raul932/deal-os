import { Boxes } from "lucide-react";
import { io } from "next/cache";
import Link from "next/link";

import { LoadError } from "@/components/LoadError";
import { categoryLabel } from "@/components/production/SlotCard";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { toCents } from "@/lib/pricing";
import { formatEurWhole, LEVEL_LABEL, STATUS_LABEL, type Slot } from "@/lib/production";

const COLUMNS = ["Production", "Scene", "Category", "Level", "Price", "Status"] as const;

/** The organization's Vault slots from `GET /api/vault`, one row each. Filters come in #31. */
export async function VaultList() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let slots: Slot[];
  try {
    slots = await unwrap(serverApi.GET("/api/vault"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  if (slots.length === 0) {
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

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="w-full min-w-[40rem] text-left text-sm">
        <thead className="border-b border-border text-muted-foreground">
          <tr>
            {COLUMNS.map((c) => (
              <th key={c} scope="col" className={`px-4 py-3 font-medium ${c === "Price" ? "text-right" : ""}`}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {slots.map((slot) => (
            <tr key={slot.id}>
              <td className="px-4 py-3 font-medium">{slot.production_title}</td>
              <td className="px-4 py-3">{`Scene ${slot.scene_number} · ${slot.scene_heading}`}</td>
              <td className="px-4 py-3 capitalize">{categoryLabel(slot.category)}</td>
              <td className="px-4 py-3">{slot.integration_level ? LEVEL_LABEL[slot.integration_level] : "—"}</td>
              <td className="px-4 py-3 text-right tabular-nums">{formatEurWhole(toCents(slot.value_eur))}</td>
              <td className="px-4 py-3">{STATUS_LABEL[slot.status]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
