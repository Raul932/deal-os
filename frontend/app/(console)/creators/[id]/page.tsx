import { Suspense } from "react";
import { Panel } from "@/components/bits";
import { CreatorProfileView } from "@/components/CreatorProfileView";
import { CreatorProfileSkeleton } from "@/components/CreatorSkeletons";
import { BackToCreators } from "./back-link";

/** `/creators/<id>` loaded directly (a reload, Radar's cooldown links): the drawer's profile as a page. */
export default function Page(props: PageProps<"/creators/[id]">) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <BackToCreators />
      <Panel className="p-5">
        {/* The id is a runtime param and the profile is fetched per request: both stream in. */}
        <Suspense fallback={<CreatorProfileSkeleton />}>
          <CreatorProfileView params={props.params} />
        </Suspense>
      </Panel>
    </div>
  );
}
