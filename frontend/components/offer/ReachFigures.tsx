import { cn } from "cn";
import { formatViews } from "@/lib/creators";
import { formatEur } from "@/lib/pricing";

/** What the two figures are (#131): said wherever they are shown. */
export const REACH_LABEL = "A projection from each creator's median views per post (last 10 posts) times the posts in their package. Creators only.";

/**
 * The offer's projected views and CPM (#131), with the label that they are a projection: on the
 * deal page's totals bar and on the client link. Shown only, never used to pick a creator.
 */
export function ReachFigures({
  projectedViews,
  cpmCents,
  className,
}: {
  projectedViews: number;
  /** Null when no included creator has views. */
  cpmCents: number | null;
  className?: string;
}) {
  return (
    <div aria-label="Reach" role="group" className={cn("flex flex-col gap-1.5", className)}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Projected views</dt>
        <dd className="text-right font-medium tabular-nums">{formatViews(projectedViews)}</dd>
        <dt className="text-muted-foreground">Offer CPM</dt>
        <dd className="text-right font-medium tabular-nums">{cpmCents === null ? "no CPM" : formatEur(cpmCents)}</dd>
      </dl>
      <p className="text-xs text-pretty text-muted-foreground">{REACH_LABEL}</p>
    </div>
  );
}
