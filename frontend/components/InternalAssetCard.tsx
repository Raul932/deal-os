import { Music, Tent } from "lucide-react";
import type { InternalAsset } from "@/lib/offer-state";
import { formatEur, toCents } from "@/lib/pricing";

/**
 * One of the group's own assets in Tier 2 at its configured price: an owned event (a tent) or a
 * catalog track (a music note).
 */
export function InternalAssetCard({ asset }: { asset: InternalAsset }) {
  const Icon = asset.kind === "music_sync" ? Music : Tent;
  return (
    <article aria-label={asset.name} className="flex flex-col gap-3 rounded-xl border border-border bg-card p-5">
      <div className="flex items-center gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted">
          <Icon aria-hidden data-icon={asset.kind === "music_sync" ? "music" : "event"} className="size-5 text-muted-foreground" />
        </span>
        <p className="font-semibold">{asset.name}</p>
      </div>
      <p className="text-sm text-muted-foreground">{asset.description}</p>
      <p className="mt-auto border-t border-border pt-3 text-lg font-semibold tabular-nums">
        {formatEur(toCents(asset.price_eur))}
      </p>
    </article>
  );
}
