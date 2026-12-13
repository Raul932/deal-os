import { Suspense } from "react";
import { PageContainer, PageHeader } from "@/components/bits";
import { VaultSkeleton } from "@/components/vault/VaultSkeleton";
import { VaultView } from "@/components/vault/VaultView";

export default function Page() {
  return (
    <PageContainer>
      <PageHeader
        eyebrow="Inventory Vault"
        title="Everything the group can sell beyond creator posts."
        lede="Placements in productions, events and catalog tracks."
      />
      {/* The Vault is read per request for the active organization, so it streams in. */}
      <Suspense fallback={<VaultSkeleton />}>
        <VaultView />
      </Suspense>
    </PageContainer>
  );
}
