"use client";

import { ExternalLink, Pencil } from "lucide-react";
import Link from "next/link";
import { useId } from "react";

import { StatusPill } from "@/components/deals/StatusPill";
import { Button } from "@/components/ui/button";
import { toCents } from "@/lib/pricing";
import { formatEurWhole } from "@/lib/production";
import { cn } from "@/lib/utils";
import { KIND_LABEL, assetDealsLine, viewsLabel, type OwnAsset } from "@/lib/vault";
import { TrackTheme } from "./TrackTheme";

const label = "mb-2 text-xs font-medium text-muted-foreground";
const textLink =
  "inline-flex items-center gap-1 text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring";

/**
 * The chosen own asset: its price, partner brands (events), a track's theme and categories, the
 * deals that include it and the script scenes it fits. An asset is not exclusive, so it has no
 * status and no hold. `categories` are the sponsor categories a track can be given; `autoRead`
 * reads a track just added, and `onAutoRead` says that first attempt has ended.
 */
export function AssetPanel({
  asset,
  onEdit,
  categories = [],
  autoRead = false,
  onAutoRead,
}: {
  asset: OwnAsset;
  onEdit(): void;
  categories?: readonly string[];
  autoRead?: boolean;
  onAutoRead?: () => void;
}) {
  const headingId = useId();
  const isTrack = asset.kind === "music_sync";
  const video = isTrack
    ? [asset.artist, asset.views != null ? `${viewsLabel(asset.views)} on YouTube` : null].filter(Boolean).join(" · ")
    : "";

  return (
    <section
      aria-labelledby={headingId}
      className="flex min-w-0 flex-col gap-5 rounded-xl border border-border bg-card p-4"
    >
      <header className="flex flex-col gap-1">
        <div className="flex items-start gap-2">
          <h2 id={headingId} className="min-w-0 font-semibold break-words">
            {asset.name}
          </h2>
          <span className="ml-auto shrink-0 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium">
            {KIND_LABEL[asset.kind]}
          </span>
        </div>
        {video && <p className="text-sm text-muted-foreground">{video}</p>}
        {asset.description && <p className="text-sm text-muted-foreground">{asset.description}</p>}
        {isTrack && asset.url && (
          <a href={asset.url} target="_blank" rel="noreferrer" className={cn(textLink, "self-start")}>
            Open the video
            <ExternalLink aria-hidden className="size-3.5" />
          </a>
        )}
      </header>

      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-2">
        <span className="text-2xl font-semibold tracking-tight tabular-nums">
          {formatEurWhole(toCents(asset.price_eur))}
        </span>
        <Button type="button" variant="outline" onClick={onEdit} className="ml-auto min-h-9 gap-1.5 px-3">
          <Pencil aria-hidden className="size-3.5" />
          Edit
        </Button>
      </div>

      {asset.kind === "owned_event" && (
        <div>
          <h3 className={label}>Partner brands</h3>
          {asset.partners.length > 0 ? (
            <ul aria-label="Partner brands" className="flex flex-wrap gap-1.5">
              {asset.partners.map((brand) => (
                <li key={brand} className="rounded-full border border-border px-2.5 py-0.5 text-xs">
                  {brand}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No partner brands.</p>
          )}
          <p className="mt-1.5 text-xs text-muted-foreground">A competitor of a partner is never offered this event.</p>
        </div>
      )}

      {isTrack && <TrackTheme asset={asset} categories={categories} autoRead={autoRead} onAutoRead={onAutoRead} />}

      <div>
        <h3 className={label}>Where it is being sold</h3>
        <div className="overflow-hidden rounded-lg border border-border">
          <p className="bg-muted/50 px-3 py-2 text-sm font-semibold">{assetDealsLine(asset.deals.length)}</p>
          {asset.deals.length > 0 && (
            <ul aria-label="Deals that include this asset">
              {asset.deals.map((deal) => (
                <li
                  key={deal.offer_id}
                  className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-t border-border px-3 py-2.5 text-sm"
                >
                  <span className="font-semibold">{deal.brand}</span>
                  <Link href={`/offers/${deal.offer_id}`} className={textLink}>
                    {`Deal #${deal.offer_id}`}
                  </Link>
                  <StatusPill status={deal.status} />
                </li>
              ))}
            </ul>
          )}
        </div>
        <p className="mt-1.5 text-xs text-muted-foreground">Several brands can buy it: no deal holds it.</p>
      </div>

      <div>
        <h3 className={label}>Scenes it fits</h3>
        {asset.fits.length > 0 ? (
          <ul aria-label="Scenes it fits" className="flex flex-col gap-3 text-sm">
            {asset.fits.map((fit, i) => (
              <li key={`${fit.production_id}-${fit.scene_number}-${i}`} className="flex flex-col gap-0.5">
                <Link href={`/script-to-sponsors/${fit.production_id}`} className={cn(textLink, "self-start")}>
                  {`${fit.production_title} · Scene ${fit.scene_number}`}
                </Link>
                <span className="text-xs text-muted-foreground">{fit.scene_heading}</span>
                {fit.reason && <span>{fit.reason}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No script scene fits it yet.</p>
        )}
      </div>
    </section>
  );
}
