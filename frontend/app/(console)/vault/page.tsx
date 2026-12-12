import { Suspense } from "react";
import { VaultList } from "@/components/vault/VaultList";
import { VaultSkeleton } from "@/components/vault/VaultSkeleton";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Inventory Vault</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Every sellable slot across the group&apos;s productions.
        </p>
      </header>
      {/* The Vault is read per request for the active organization, so it streams in. */}
      <Suspense fallback={<VaultSkeleton />}>
        <VaultList />
      </Suspense>
    </section>
  );
}
