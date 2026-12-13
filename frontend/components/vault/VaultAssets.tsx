"use client";

import { Music, Tent } from "lucide-react";

import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import { cn } from "@/lib/utils";
import { assetCount, assetDealsLine, fitsLine, viewsLabel, type OwnAsset, type OwnAssetKind } from "@/lib/vault";

/** The line under an asset's name: a track's views and artist, an event's description. */
export function assetSubline(asset: OwnAsset): string {
  if (asset.kind === "music_sync") {
    const parts = [asset.views != null ? `${viewsLabel(asset.views)} on YouTube` : null, asset.artist];
    const line = parts.filter(Boolean).join(" · ");
    return line || asset.description;
  }
  return asset.description;
}

export const KIND_ICON: Record<OwnAssetKind, typeof Music> = { owned_event: Tent, music_sync: Music };

function AssetRow({ asset, selected, onSelect }: { asset: OwnAsset; selected: boolean; onSelect(): void }) {
  const Icon = KIND_ICON[asset.kind];
  const sub = assetSubline(asset);
  return (
    <button
      type="button"
      aria-current={selected ? "true" : undefined}
      onClick={onSelect}
      className={cn(
        "grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2.5 text-left outline-none last:border-b-0 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset sm:grid-cols-[3.5rem_minmax(0,1.5fr)_5.5rem_minmax(7rem,1fr)]",
        selected ? "bg-primary/10" : "hover:bg-muted/40",
      )}
    >
      <span className="hidden h-9 w-14 items-center justify-center rounded-md bg-muted text-muted-foreground sm:flex">
        <Icon aria-hidden className="size-4" />
      </span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{asset.name}</span>
        {sub && <span className="block truncate text-xs text-muted-foreground">{sub}</span>}
      </span>
      <span className="text-right text-sm font-semibold tabular-nums">{formatEurWhole(toCents(asset.price_eur))}</span>
      <span className="col-span-2 flex min-w-0 flex-col items-start gap-0.5 sm:col-span-1">
        <span className="text-xs">{assetDealsLine(asset.deals.length)}</span>
        {asset.fits.length > 0 && (
          <span className="text-xs text-muted-foreground">{fitsLine(asset.fits.length)}</span>
        )}
      </span>
    </button>
  );
}

/**
 * One group of own assets (Events or Catalog tracks) as list rows; each opens the asset panel.
 * With no asset to show it says `empty`, or renders nothing when `empty` is not given.
 */
export function VaultAssets({
  title,
  kind,
  assets,
  selectedId,
  onSelect,
  empty,
}: {
  title: string;
  kind: OwnAssetKind;
  assets: readonly OwnAsset[];
  selectedId: number | null;
  onSelect(id: number): void;
  empty?: string;
}) {
  if (assets.length === 0 && !empty) return null;
  return (
    <section aria-label={title} className="overflow-hidden rounded-xl border border-border bg-card">
      <header className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1 border-b border-border px-4 py-2.5">
        <h2 className="text-sm font-semibold">{title}</h2>
        <span className="text-xs text-muted-foreground">Not exclusive: several brands can buy the same one.</span>
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{assetCount(kind, assets.length)}</span>
      </header>
      {assets.length === 0 ? (
        <p className="px-4 py-6 text-center text-sm text-muted-foreground">{empty}</p>
      ) : (
        <div>
          {assets.map((asset) => (
            <AssetRow
              key={asset.id}
              asset={asset}
              selected={asset.id === selectedId}
              onSelect={() => onSelect(asset.id)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
