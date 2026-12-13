import type { Metadata } from "next";
import { Suspense } from "react";

import { PitchPrintSheet, PitchPrintSkeleton } from "@/components/pitch/PitchPrintSheet";

export const metadata: Metadata = {
  title: "Pitch · DealSeek",
  robots: { index: false, follow: false },
};

/**
 * A pitch as a printable page (#37), outside the console (no sidebar, no top bar). The pitch
 * modal's PDF button stores the edited pitch in the browser and opens `?key=`; the browser's
 * print dialog saves it as a PDF.
 */
export default function Page() {
  return (
    <main className="light-sheet min-h-screen bg-muted px-4 py-8 sm:py-12 print:bg-transparent print:p-0">
      <Suspense fallback={<PitchPrintSkeleton />}>
        <PitchPrintSheet />
      </Suspense>
    </main>
  );
}
