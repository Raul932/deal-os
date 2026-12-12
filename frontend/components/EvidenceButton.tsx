"use client";

import { useState } from "react";
import { Eye } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Exposure } from "@/lib/exposure";
import { EvidenceViewer } from "./EvidenceViewer";

/** An "Evidence" button that opens one exposure's proof in the evidence viewer. */
export function EvidenceButton({ exposure, label }: { exposure: Exposure; label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="outline" className="min-h-11 gap-2 px-4" onClick={() => setOpen(true)}>
        <Eye aria-hidden className="size-4" />
        Evidence
      </Button>
      <EvidenceViewer exposure={exposure} label={label} open={open} onOpenChange={setOpen} />
    </>
  );
}
