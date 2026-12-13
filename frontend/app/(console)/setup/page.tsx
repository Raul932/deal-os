import { Suspense } from "react";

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
    <section className="flex max-w-3xl flex-col gap-10">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Setup</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Your organization&apos;s own brands, its sponsor catalog, its pricing rules and its
          creators. Every workspace works from these lists.
        </p>
      </header>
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
    </section>
  );
}
