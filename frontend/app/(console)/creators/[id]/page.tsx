import { Suspense } from "react";
import { CreatorProfileView } from "@/components/CreatorProfileView";
import { CreatorProfileSkeleton } from "@/components/CreatorSkeletons";
import { BackToCreators } from "./back-link";

export default function Page(props: PageProps<"/creators/[id]">) {
  return (
    <section className="flex flex-col gap-6">
      <BackToCreators />
      {/* The id is a runtime param and the profile is fetched per request: both stream in. */}
      <Suspense fallback={<CreatorProfileSkeleton />}>
        <CreatorProfileView params={props.params} />
      </Suspense>
    </section>
  );
}
