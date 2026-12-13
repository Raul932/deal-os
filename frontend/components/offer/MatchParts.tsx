import type { OfferCreator } from "@/lib/offer-state";

type ScoreParts = OfferCreator["score_parts"];

const PARTS: readonly { key: keyof ScoreParts; label: string }[] = [
  { key: "brand_fit", label: "Brand fit" },
  { key: "audience_fit", label: "Audience" },
  { key: "engagement_momentum", label: "Momentum" },
  { key: "category_affinity", label: "Category" },
  { key: "tone_fit", label: "Tone" },
];

/** The five parts of the match score, each a bar out of 100; a part with no data says so. */
export function MatchParts({ parts }: { parts: ScoreParts }) {
  return (
    <ul aria-label="Match parts" className="flex flex-col gap-1.5 text-sm">
      {PARTS.map(({ key, label }) => {
        const value = parts[key];
        const score = value === null || value === undefined ? null : Math.round(Math.min(1, Math.max(0, value)) * 100);
        return (
          <li key={key} className="grid grid-cols-[5.5rem_1fr_3.5rem] items-center gap-2">
            <span className="text-muted-foreground">{label}</span>
            {score === null ? (
              <span aria-hidden className="h-1.5 rounded-full border border-dashed border-muted-foreground/40" />
            ) : (
              <span
                role="meter"
                aria-label={`${label} match`}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={score}
                className="h-1.5 overflow-hidden rounded-full bg-muted"
              >
                <span className="block h-full rounded-full bg-primary" style={{ width: `${score}%` }} />
              </span>
            )}
            <span className={score === null ? "text-right text-xs text-muted-foreground" : "text-right tabular-nums"}>
              {score === null ? "no data" : score}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
