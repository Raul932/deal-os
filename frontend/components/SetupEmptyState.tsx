import { Settings } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";

/** A workspace with nothing to show yet for this organization: points to Setup. */
export function SetupEmptyState({ title, body }: { title: string; body: string }) {
  return (
    <div className="flex max-w-xl flex-col items-start gap-4 rounded-xl border border-dashed border-border p-6">
      <div>
        <p className="font-medium">{title}</p>
        <p className="mt-1 text-sm text-muted-foreground">{body}</p>
      </div>
      <Link href="/setup" className={buttonVariants({ variant: "outline", className: "min-h-11 gap-2 px-4" })}>
        <Settings aria-hidden />
        Open Setup
      </Link>
    </div>
  );
}
