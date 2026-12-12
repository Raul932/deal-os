import { FlaskConical } from "lucide-react";

/**
 * Says on screen that a workspace shows fixture data, never live results. Phases 3 and 4
 * delete the one line that renders it once the real endpoints land.
 */
export function MockDataBanner() {
  return (
    <div
      role="note"
      className="flex max-w-2xl flex-wrap items-center gap-3 rounded-xl border border-severity-soft/50 bg-severity-soft/10 px-4 py-3 text-sm"
    >
      <span className="inline-flex items-center gap-1.5 rounded-full border border-severity-soft/60 px-2.5 py-0.5 font-semibold text-severity-soft">
        <FlaskConical aria-hidden className="size-4" />
        Mock data
      </span>
      <span className="text-muted-foreground">
        Fixture data from the backend&apos;s stub endpoints, not live results.
      </span>
    </div>
  );
}
