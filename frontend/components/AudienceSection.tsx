import { cn } from "cn";
import {
  AGE_BANDS,
  bandLabel,
  formatShare,
  shareLabel,
  sentimentLabel,
  sortedShares,
  topShares,
  type Audience,
} from "@/lib/audience";
import { AudienceSourceBadge } from "./AudienceChips";
import { Meter } from "./bits";

const TOP_COUNTRIES = 5;

const SENTIMENT_TONE: Record<string, string> = {
  Positive: "text-clean",
  Mixed: "text-warn",
  Negative: "text-block",
};

/** Inline list items joined by " · " (drawn by CSS, so the items' text stays theirs). */
const INLINE = "inline-flex flex-wrap gap-x-1 [&>li+li]:before:mr-1 [&>li+li]:before:content-['·']";

/**
 * The creator profile's audience in v0's look: the source pill, age bands as bars, then
 * countries, languages and sentiment on one line.
 */
export function AudienceSection({ audience }: { audience: Audience | null }) {
  const sentiment = audience ? sentimentLabel(audience.sentiment) : null;
  return (
    <section aria-labelledby="audience" className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <h2 id="audience" className="font-semibold">
          Audience
        </h2>
        {audience && <AudienceSourceBadge audience={audience} />}
      </div>
      {!audience ? (
        <p className="text-sm text-muted-foreground">No audience data yet</p>
      ) : (
        <>
          {AGE_BANDS.every((band) => audience.age_band_shares[band] === undefined) && (
            <p className="text-xs text-muted-foreground">Age: unknown</p>
          )}
          <ul aria-label="Age bands" className="flex flex-col gap-2">
            {AGE_BANDS.map((band) => {
              const share = audience.age_band_shares[band];
              return (
                <li key={band} className="grid grid-cols-[3.5rem_1fr_2.5rem] items-center gap-2 text-xs">
                  <span className="text-muted-foreground">{bandLabel(band)}</span>
                  {/* A band the data leaves out is unknown, never a 0% claim: no bar, a dash. */}
                  {share === undefined ? <span aria-hidden /> : <Meter value={share * 200} />}
                  <span className={cn("num text-right", share === undefined && "text-muted-foreground")}>
                    {share === undefined ? "—" : formatShare(share)}
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="num flex flex-wrap items-center gap-x-1 text-sm">
            <ShareList label="Countries" shares={topShares(audience.country_shares, TOP_COUNTRIES)} />
            <span aria-hidden>·</span>
            <ShareList label="Languages" shares={sortedShares(audience.language_mix)} />
            {sentiment && (
              <>
                <span aria-hidden>·</span>
                <span>
                  Sentiment{" "}
                  <span className={SENTIMENT_TONE[sentiment]}>
                    {sentiment} · {audience.sentiment?.toFixed(2)}
                  </span>
                </span>
              </>
            )}
          </div>
        </>
      )}
    </section>
  );
}

function ShareList({ label, shares }: { label: string; shares: [string, number][] }) {
  return (
    <ul aria-label={label} className={INLINE}>
      {shares.length === 0 ? (
        <li className="text-muted-foreground">—</li>
      ) : (
        shares.map(([key, share]) => (
          <li key={key} className="inline-flex gap-1">
            <span>{shareLabel(key)}</span>
            <span>{formatShare(share)}</span>
          </li>
        ))
      )}
    </ul>
  );
}
