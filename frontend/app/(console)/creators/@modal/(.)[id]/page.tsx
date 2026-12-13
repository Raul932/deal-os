import { Suspense } from "react";
import { CreatorProfileView } from "@/components/CreatorProfileView";
import { CreatorProfileSkeleton } from "@/components/CreatorSkeletons";
import { CreatorSheet } from "@/components/creators/CreatorSheet";

/** A card's click on the Creators list: the profile opens in a drawer over the list. */
export default function Page(props: PageProps<"/creators/[id]">) {
  return (
    <CreatorSheet>
      <Suspense fallback={<CreatorProfileSkeleton />}>
        <CreatorProfileView params={props.params} />
      </Suspense>
    </CreatorSheet>
  );
}
