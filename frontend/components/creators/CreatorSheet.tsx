"use client";

import type { ReactNode } from "react";
import { useRouter } from "next/navigation";
import { Sheet, SheetContent } from "@/components/ui/sheet";

/**
 * The creator profile as v0's right-hand drawer over the Creators list. It is the intercepted
 * `/creators/<id>` route, so closing it (Escape, the close button, a click outside) goes back in
 * history: the address returns to `/creators` with the filters it had.
 */
export function CreatorSheet({ children }: { children: ReactNode }) {
  const router = useRouter();
  return (
    <Sheet open onOpenChange={(open) => !open && router.back()}>
      <SheetContent aria-labelledby="creator-name" className="w-full overflow-y-auto sm:max-w-2xl">
        {/* The close button sits top right: the header's Edit details leaves it room. */}
        <div className="p-5 [&_[data-slot=profile-actions]]:mr-8">{children}</div>
      </SheetContent>
    </Sheet>
  );
}
