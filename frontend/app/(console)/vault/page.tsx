import { Suspense } from "react";
import { VaultSkeleton } from "@/components/vault/VaultSkeleton";
import { VaultView } from "@/components/vault/VaultView";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Inventory Vault</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Everything the group can sell beyond creator posts: placements in productions, events and catalog
          tracks.
        </p>
      </header>
      {/* The Vault is read per request for the active organization, so it streams in. */}
      <Suspense fallback={<VaultSkeleton />}>
        <VaultView />
      </Suspense>
    </section>
  );
}
