import { Suspense } from "react";

import { PageContainer, PageHeader } from "@/components/bits";
import { AddBrandForm } from "@/components/setup/AddBrandForm";
import { BrandList } from "@/components/setup/BrandList";
import { PricingRulesSection } from "@/components/setup/PricingRulesSection";
import { SetupChecklist } from "@/components/setup/SetupChecklist";
import { SetupCreatorList } from "@/components/setup/SetupCreatorList";
import { SetupListSkeleton } from "@/components/setup/SetupSkeletons";
import { SponsorList } from "@/components/setup/SponsorList";
import { SponsorSuggestions } from "@/components/setup/SponsorSuggestions";

export default function Page() {
  return (
    <PageContainer size="6xl">
      <PageHeader
        eyebrow="Setup"
        title="Your organization's own brands, sponsor catalog, pricing rules and creators."
        lede="Every workspace works from these lists."
      />
      <Suspense fallback={<SetupListSkeleton label="the setup checklist" />}>
        <SetupChecklist />
      </Suspense>
      {/* Each list reads the org cookie and calls the backend per request, so it streams in. */}
      <Suspense fallback={<SetupListSkeleton label="your brands" />}>
        <BrandList before={<AddBrandForm />} />
      </Suspense>
      <Suspense fallback={<SetupListSkeleton label="suggested sponsors" />}>
        <SponsorSuggestions />
      </Suspense>
      <Suspense fallback={<SetupListSkeleton label="sponsors" />}>
        <SponsorList />
      </Suspense>
      <Suspense fallback={<SetupListSkeleton label="pricing rules" />}>
        <PricingRulesSection />
      </Suspense>
      <Suspense fallback={<SetupListSkeleton label="creators" />}>
        <SetupCreatorList />
      </Suspense>
    </PageContainer>
  );
}
