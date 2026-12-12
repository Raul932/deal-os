"use client";

import { CircleAlert, CircleCheck, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { useProductionRuns } from "@/lib/production-runs";
import type { ProductionSummary } from "@/lib/script-runs";

/** At most this many messages at once, newest on top. */
export const MAX_NOTICES = 3;

const resultsHref = (id: number) => `/script-to-sponsors/${id}`;

/**
 * Bottom-right messages for the script runs this page saw finish (#116). Each stays until it is
 * opened or dismissed; no timer. The production whose results are open gets none: the page
 * itself shows it. Reads the pathname, so the layout renders it inside its own Suspense.
 */
export function RunNotice() {
  const { notices, dismiss } = useProductionRuns();
  const pathname = usePathname();

  // The results of a finished run are already open: its message would repeat the page.
  useEffect(() => {
    for (const n of notices) if (pathname === resultsHref(n.id)) dismiss(n.id);
  }, [notices, pathname, dismiss]);

  const shown = notices
    .filter((n) => pathname !== resultsHref(n.id))
    .slice(-MAX_NOTICES)
    .reverse();
  if (shown.length === 0) return null;
  return (
    <div role="status" aria-live="polite" className="fixed right-6 bottom-6 z-50 flex w-80 flex-col gap-2">
      {shown.map((n) => (
        <NoticeCard key={n.id} notice={n} onClose={() => dismiss(n.id)} />
      ))}
    </div>
  );
}

function NoticeCard({ notice, onClose }: { notice: ProductionSummary; onClose: () => void }) {
  const ready = notice.status === "ready";
  const Icon = ready ? CircleCheck : CircleAlert;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-border bg-popover p-4 text-sm text-popover-foreground shadow-lg">
      <Icon aria-hidden className={ready ? "mt-0.5 size-4 shrink-0 text-primary" : "mt-0.5 size-4 shrink-0 text-destructive"} />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="font-medium">{ready ? `${notice.title} is ready` : `${notice.title} could not be analyzed`}</p>
        <p className="text-muted-foreground">
          {ready ? `${notice.draft_slots} sponsor slots to review` : (notice.error ?? "The analysis failed")}
        </p>
        <Link
          href={resultsHref(notice.id)}
          onClick={onClose}
          className={buttonVariants({ variant: "outline", size: "sm", className: "mt-1 self-start" })}
        >
          {ready ? "Open" : "See why"}
        </Link>
      </div>
      <Button variant="ghost" size="icon-xs" aria-label="Dismiss" onClick={onClose}>
        <X aria-hidden />
      </Button>
    </div>
  );
}
