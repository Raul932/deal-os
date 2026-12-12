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

const TOP_COUNTRIES = 5;

/** The creator profile's audience: age bands as bars, countries and languages, sentiment. */
export function AudienceSection({ audience }: { audience: Audience | null }) {
  const sentiment = audience ? sentimentLabel(audience.sentiment) : null;
  return (
    <section aria-labelledby="audience" className="flex flex-col gap-4">
      <h2 id="audience" className="text-lg font-semibold">
        Audience
      </h2>
      {!audience ? (
        <p className="text-sm text-muted-foreground">No audience data yet</p>
      ) : (
        <>
          <p>
            <AudienceSourceBadge audience={audience} />
          </p>
          <div className="grid gap-6 rounded-xl border border-border bg-card p-5 md:grid-cols-[2fr_1fr_1fr]">
            <div className="flex flex-col gap-2">
              <h3 className="text-sm font-medium text-muted-foreground">Age</h3>
              {AGE_BANDS.every((band) => audience.age_band_shares[band] === undefined) && (
                <p className="text-sm text-muted-foreground">Age: unknown</p>
              )}
              <ul aria-label="Age bands" className="flex flex-col gap-2">
                {AGE_BANDS.map((band) => {
                  const share = audience.age_band_shares[band];
                  // A band the data leaves out is unknown, never a 0% claim.
                  if (share === undefined) {
                    return (
                      <li key={band} className="grid grid-cols-[3.5rem_1fr_3rem] items-center gap-3 text-sm">
                        <span>{bandLabel(band)}</span>
                        <span aria-hidden />
                        <span className="text-right text-muted-foreground">—</span>
                      </li>
                    );
                  }
                  return (
                    <li key={band} className="grid grid-cols-[3.5rem_1fr_3rem] items-center gap-3 text-sm">
                      <span>{bandLabel(band)}</span>
                      <span aria-hidden className="h-2 overflow-hidden rounded-full bg-muted">
                        <span className="block h-full rounded-full bg-primary" style={{ width: formatShare(share) }} />
                      </span>
                      <span className="text-right tabular-nums">{formatShare(share)}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
            <ShareList label="Countries" shares={topShares(audience.country_shares, TOP_COUNTRIES)} />
            <ShareList label="Languages" shares={sortedShares(audience.language_mix)} />
          </div>
          {sentiment && (
            <p className="text-sm">
              <span className="text-muted-foreground">Sentiment </span>
              <span className="font-medium tabular-nums">
                {sentiment} · {audience.sentiment?.toFixed(2)}
              </span>
            </p>
          )}
        </>
      )}
    </section>
  );
}

function ShareList({ label, shares }: { label: string; shares: [string, number][] }) {
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-medium text-muted-foreground">{label}</h3>
      <ul aria-label={label} className="flex flex-col gap-1.5 text-sm">
        {shares.length === 0 ? (
          <li className="text-muted-foreground">—</li>
        ) : (
          shares.map(([key, share]) => (
            <li key={key} className="flex justify-between gap-3">
              <span>{shareLabel(key)}</span>
              <span className="tabular-nums">{formatShare(share)}</span>
            </li>
          ))
        )}
      </ul>
    </div>
  );
}
