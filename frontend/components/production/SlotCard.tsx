import { Ban, Heart } from "lucide-react";
import { EvidenceButton } from "@/components/EvidenceButton";
import { PreviewPanel } from "@/components/PreviewPanel";
import { toCents } from "@/lib/pricing";
import { formatEurWhole, LEVEL_LABEL, playedBy, type CastMember, type Slot } from "@/lib/production";
import { previewBrands } from "@/lib/vault";
import { BeforeAfter } from "./BeforeAfter";
import { SlotActions } from "./SlotActions";

export const categoryLabel = (category: string) => category.replaceAll("_", " ");

/**
 * One sponsor slot: what it is, its fit and value, who fits and who is blocked, who plays it,
 * and its concept preview for a suggested brand (or one typed by hand).
 */
export function SlotCard({ slot, cast = [] }: { slot: Slot; cast?: readonly CastMember[] }) {
  const actor = playedBy(slot, cast);
  const facts = [
    slot.integration_level && LEVEL_LABEL[slot.integration_level],
    slot.character && `Character ${slot.character}`,
    actor && `played by ${actor.name}`,
  ].filter(Boolean);

  return (
    <article className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h4 className="font-semibold capitalize">{categoryLabel(slot.category)}</h4>
          <p className="text-sm text-muted-foreground">{facts.join(" · ")}</p>
        </div>
        <p className="text-lg font-semibold tabular-nums">
          {formatEurWhole(toCents(slot.value_eur))}
        </p>
      </header>

      {slot.fit_score != null && (
        <p className="text-sm">
          <span className="font-medium">Narrative Fit {slot.fit_score}/10</span>
          {slot.fit_reason && <span className="text-muted-foreground"> · {slot.fit_reason}</span>}
        </p>
      )}

      {slot.source_lines.length > 0 && (
        <blockquote className="border-l-2 border-border pl-3 text-sm italic text-muted-foreground">
          {slot.source_lines.map((line, i) => (
            <p key={i}>{line}</p>
          ))}
        </blockquote>
      )}

      {slot.suggested_brands.length > 0 && (
        <ul aria-label="Suggested brands" className="flex flex-wrap gap-2">
          {slot.suggested_brands.map((b) => (
            <li
              key={b.brand}
              title={b.reason}
              className="inline-flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-sm"
            >
              {b.brand}
              {b.is_affinity && (
                <span className="inline-flex items-center gap-1 text-severity-clean">
                  <Heart aria-hidden className="size-3.5" />
                  Affinity
                </span>
              )}
            </li>
          ))}
        </ul>
      )}

      {slot.blocked_brands.map((b) => (
        <div
          key={b.brand}
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-severity-hard/50 bg-severity-hard/10 p-3"
        >
          <div className="flex items-start gap-2 text-sm">
            <Ban aria-hidden className="mt-0.5 size-4 shrink-0 text-severity-hard" />
            <div>
              <p className="font-medium">{`Blocked: ${b.brand}`}</p>
              <p className="text-muted-foreground">{b.reason}</p>
            </div>
          </div>
          {b.exposure && <EvidenceButton exposure={b.exposure} label="Blocked brand" />}
        </div>
      ))}

      {slot.rewrite && <BeforeAfter rewrite={slot.rewrite} />}

      <PreviewPanel key={`preview-${slot.id}`} slot={slot} brands={previewBrands(slot, [])} heading="h5" />

      {/* Keyed on the slot, so a refresh never remounts it while a request is in flight. */}
      <SlotActions key={slot.id} slot={slot} />
    </article>
  );
}
