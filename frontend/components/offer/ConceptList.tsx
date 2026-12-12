import { ChevronDown } from "lucide-react";

import type { OfferCreator } from "@/lib/offer-state";

/** "Costi Max" → "Costi": the concepts are written in the creator's own voice. */
function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name;
}

/** The in-voice concepts saved with the offer, folded until opened; nothing without any. */
export function ConceptList({ name, concepts }: { name: string; concepts: OfferCreator["concepts"] }) {
  if (concepts.length === 0) return null;
  const count = concepts.length === 1 ? "1 concept" : `${concepts.length} concepts`;

  return (
    <details className="group rounded-lg border border-border">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 rounded-lg px-3 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        {`${count} in ${firstName(name)}'s voice`}
        <ChevronDown
          aria-hidden
          className="size-4 text-muted-foreground transition-transform group-open:rotate-180 motion-reduce:transition-none"
        />
      </summary>
      <ol className="flex flex-col divide-y divide-border border-t border-border">
        {concepts.map((concept, i) => (
          // Concepts carry no id of their own and are never reordered.
          <li key={`${concept.title}-${i}`} className="flex flex-col gap-1.5 px-3 py-3 text-sm">
            {/* Real formats run long ("TikTok vertical, live clip remixat, aproximativ 40 s"):
                on their own line, so the title keeps the card's width. */}
            <div className="flex flex-col gap-0.5">
              <p className="font-medium">{concept.title}</p>
              <p className="text-xs text-muted-foreground">{concept.format}</p>
            </div>
            <p className="flex gap-1.5 text-muted-foreground">
              <span className="text-foreground">Hook:</span>
              <span>{concept.hook}</span>
            </p>
            {concept.beats.length > 0 && (
              <ol aria-label="Beats" className="ml-4 list-decimal text-muted-foreground">
                {concept.beats.map((beat, j) => (
                  <li key={j}>{beat}</li>
                ))}
              </ol>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}
