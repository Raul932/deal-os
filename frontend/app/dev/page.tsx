import { Suspense } from "react";
import { G0Panel } from "./g0-panel";

export const metadata = { title: "G0 · DealSeek" };

export default function DevPage() {
  return (
    <main className="mx-auto w-full max-w-3xl px-8 py-12">
      <h1 className="text-2xl font-semibold tracking-tight">Gate G0</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        The frontend talking to the backend stub: the stub&apos;s offer, read through the typed
        client, and a streamed stub run. Everything here is the backend&apos;s mock fixture.
      </p>
      <Suspense fallback={<p className="mt-8 text-sm text-muted-foreground">Loading…</p>}>
        <G0Panel />
      </Suspense>
    </main>
  );
}
