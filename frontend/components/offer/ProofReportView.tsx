import { formatViews } from "@/lib/creators";
import { formatEur, toCents } from "@/lib/pricing";
import { messageLine, sentimentLine, trackingLine, type ProofReport } from "@/lib/results";
import { sheetDate, sheetDateTime } from "@/lib/share";

const MISSING = "—";
const PLATFORM = { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram" } as const;

const cpm = (eur: number | null | undefined) => (eur == null ? MISSING : formatEur(toCents(eur)));
const count = (n: number | null | undefined) => (n == null ? MISSING : formatViews(n));

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg border border-border bg-background p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value}</dd>
      {sub ? <dd className="text-xs text-muted-foreground tabular-nums">{sub}</dd> : null}
    </div>
  );
}

/**
 * One creator's proof report (#131 Part C, #41): the post's views, CPM, likes and comments as the
 * platform reported them at check time, next to the projection the price was built on; then
 * whether the post carries the tracked link or the code, the disclosure, each mandatory message,
 * the comment sentiment about the sponsor and about the creator, the notes, and the ledger line.
 */
export function ProofReportView({ report }: { report: ProofReport }) {
  const sponsor = report.sponsor_sentiment ?? null;
  const creator = report.creator_sentiment ?? null;
  const exposure = report.new_exposure ?? null;
  return (
    <section aria-label="Proof report" className="flex flex-col gap-3 text-sm">
      <p className="text-xs text-muted-foreground">
        {PLATFORM[report.platform]} ·{" "}
        <a href={report.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
          the post
        </a>{" "}
        · checked {sheetDateTime(report.checked_at)}
      </p>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Tile label="Actual views" value={count(report.views)} sub={`projected ${formatViews(report.projected_views)}`} />
        <Tile label="Actual CPM" value={cpm(report.actual_cpm_eur)} sub={`projected ${cpm(report.projected_cpm_eur)}`} />
        <Tile label="Likes" value={count(report.likes)} />
        <Tile label="Comments" value={count(report.comments)} />
      </dl>
      <p className="text-xs text-muted-foreground">Figures as the platform reported them at check time.</p>

      <ul className="flex flex-col gap-1.5">
        <li>
          <span className="font-medium">{trackingLine(report)}</span>
          {report.tracking_quote ? <span className="text-muted-foreground"> · “{report.tracking_quote}”</span> : null}
        </li>
        <li>
          {report.disclosure_found ? (
            <>
              <span className="font-medium">Disclosure found</span>
              {report.disclosure_term ? <span className="text-muted-foreground"> · {report.disclosure_term}</span> : null}
            </>
          ) : (
            <span className="font-medium">No disclosure found</span>
          )}
        </li>
        {report.messages.map((m) => (
          <li key={m.message}>
            <span className="font-medium">{messageLine(m)}</span>
            <span className="text-muted-foreground"> · {m.message}</span>
            {m.found && m.quote ? <span className="text-muted-foreground"> · “{m.quote}”</span> : null}
          </li>
        ))}
      </ul>

      {sponsor || creator ? (
        <dl className="grid gap-2 sm:grid-cols-2">
          {sponsor ? (
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-muted-foreground">
                Comments about the sponsor · {sponsor.comments}
              </dt>
              <dd className="tabular-nums">{sentimentLine(sponsor)}</dd>
            </div>
          ) : null}
          {creator ? (
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs text-muted-foreground">
                Comments about the creator · {creator.comments}
              </dt>
              <dd className="tabular-nums">{sentimentLine(creator)}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {report.notes.length > 0 ? (
        <ul aria-label="Notes" className="flex list-disc flex-col gap-0.5 pl-5 text-xs text-muted-foreground">
          {report.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}

      {exposure ? (
        <p className="text-xs text-muted-foreground">
          Added to the brand-safety ledger: paid {exposure.brand} post, {sheetDate(exposure.posted_at)}. Competitor
          briefs now see the cooldown.
        </p>
      ) : null}
    </section>
  );
}
