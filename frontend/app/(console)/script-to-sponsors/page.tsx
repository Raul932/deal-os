import { Suspense } from "react";
import { ScriptListLoader } from "@/components/production/ScriptListLoader";
import { ScriptUpload } from "@/components/production/ScriptUpload";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="flex max-w-2xl flex-col gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Script-to-Sponsors</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Drop a script. The analysis starts on its own and keeps running while you work elsewhere.
          </p>
        </div>
      </header>
      <ScriptUpload />
      {/* The scripts are read per request, so the list streams in. */}
      <Suspense fallback={<p className="text-sm text-muted-foreground">Loading your scripts…</p>}>
        <ScriptListLoader />
      </Suspense>
    </section>
  );
}
