import { Clapperboard } from "lucide-react";
import type { Slot } from "@/lib/offer-state";
import { brandKey } from "@/lib/brief-form";
import { formatEur, toCents } from "@/lib/pricing";

/** A published Vault slot in Tier 2: where it sits, how deep the integration goes, its price. */
export function Tier2SlotCard({ slot, brand }: { slot: Slot; brand: string }) {
  // The Vault keeps every brand's previews for a slot: show only the offer brand's.
  const preview = slot.previews.find((p) => brandKey(p.brand) === brandKey(brand));
  return (
    <article
      aria-label={`${slot.production_title}, scene ${slot.scene_number}`}
      className="flex flex-col overflow-hidden rounded-xl border border-border bg-card"
    >
      <div className="relative aspect-video bg-muted">
        {preview ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- remote preview, any host */}
            <img
              src={preview.image_url}
              alt={`${preview.brand} ${preview.variant} preview`}
              loading="lazy"
              className="size-full object-cover"
            />
            <span className="absolute bottom-2 left-2 rounded-md bg-background/85 px-2 py-0.5 text-xs font-medium">
              Concept preview
            </span>
          </>
        ) : (
          <div className="flex size-full flex-col items-center justify-center gap-2 text-sm text-muted-foreground">
            <Clapperboard aria-hidden className="size-6" />
            No preview yet
          </div>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-3 p-5">
        <div className="flex items-baseline justify-between gap-2">
          <p className="truncate font-semibold">{slot.production_title}</p>
          <span className="shrink-0 text-sm text-muted-foreground">{slot.production_type}</span>
        </div>
        <p className="text-sm text-muted-foreground">{`Scene ${slot.scene_number} · ${slot.scene_heading}`}</p>
        <div className="mt-auto flex items-center justify-between gap-2 border-t border-border pt-3">
          <span className="rounded-full border border-border px-2.5 py-1 text-sm">
            {(slot.integration_level ?? "slot").replaceAll("_", " ")}
          </span>
          <span className="text-lg font-semibold tabular-nums">{formatEur(toCents(slot.value_eur))}</span>
        </div>
      </div>
    </article>
  );
}
