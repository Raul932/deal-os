import { Suspense } from "react";
import { PageContainer, PageHeader } from "@/components/bits";
import { ScriptListLoader } from "@/components/production/ScriptListLoader";
import { ScriptUpload } from "@/components/production/ScriptUpload";

export default function Page() {
  return (
    <PageContainer>
      <PageHeader
        eyebrow="Script-to-Sponsors"
        title="Drop a script. The analysis starts on its own and keeps running while you work elsewhere."
        lede="Every scene read for sponsor moments, priced, cast-checked and written in Before / After lines."
      />
      <ScriptUpload />
      {/* The scripts are read per request, so the list streams in. */}
      <Suspense fallback={<p className="text-sm text-muted-foreground">Loading your scripts…</p>}>
        <ScriptListLoader />
      </Suspense>
    </PageContainer>
  );
}
