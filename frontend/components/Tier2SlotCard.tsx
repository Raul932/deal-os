import { Clapperboard } from "lucide-react";
import type { OfferSlotState, Slot } from "@/lib/offer-state";
import { brandKey } from "@/lib/brief-form";
import type { FunnelStage } from "@/lib/funnel";
import { formatEur, toCents } from "@/lib/pricing";
import { cn } from "@/lib/utils";
import { RoleChip } from "./offer/RoleChip";

/**
 * The slot states another deal, a release or the Vault caused, as a badge (#142). A slot this deal holds
 * or bought, or a free one, gets none.
 */
const STATE_BADGE: Partial<Record<OfferSlotState, { text: string; tone: string }>> = {
  sold_elsewhere: { text: "Sold to another deal", tone: "border-severity-hard/50 bg-severity-hard/10" },
  held_elsewhere: { text: "Also held by another deal", tone: "border-severity-soft/50 bg-severity-soft/10" },
  not_held: { text: "Not held by this deal", tone: "border-border bg-muted text-muted-foreground" },
  gone: { text: "No longer in the Vault", tone: "border-border bg-muted text-muted-foreground" },
};

/**
 * A Vault slot in Tier 2: where it sits, how deep the integration goes, its price, its funnel role
 * (#131, marked when it serves the brief's stage), and a badge when another deal holds or bought
 * it or it has left the Vault.
 */
export function Tier2SlotCard({
  slot,
  brand,
  state,
  role = null,
  serves = false,
}: {
  slot: Slot;
  brand: string;
  state?: OfferSlotState;
  role?: FunnelStage | null;
  serves?: boolean;
}) {
  // The Vault keeps every brand's previews for a slot: show only the offer brand's.
  const preview = slot.previews.find((p) => brandKey(p.brand) === brandKey(brand));
  const badge = state ? STATE_BADGE[state] : undefined;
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
        {badge && (
          <p className={cn("self-start rounded-full border px-2.5 py-0.5 text-xs font-medium", badge.tone)}>
            {badge.text}
          </p>
        )}
        <div className="flex items-baseline justify-between gap-2">
          <p className="truncate font-semibold">{slot.production_title}</p>
          <span className="shrink-0 text-sm text-muted-foreground">{slot.production_type}</span>
        </div>
        <p className="text-sm text-muted-foreground">{`Scene ${slot.scene_number} · ${slot.scene_heading}`}</p>
        <RoleChip role={role} serves={serves} />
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
