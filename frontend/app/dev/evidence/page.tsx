import { SeverityBadge } from "@/components/SeverityBadge";
import { EXPOSURE_TYPE_LABEL, formatPostedAt } from "@/lib/exposure";
import { MOCK_EXPOSURES } from "@/lib/exposure.mocks";

export const metadata = { title: "Evidence components · DealSeek" };

export default function EvidenceDevPage() {
  return (
    <main className="mx-auto w-full max-w-3xl px-8 py-12">
      <p className="inline-flex rounded-full border border-severity-soft/40 bg-severity-soft/15 px-3 py-1 text-xs font-semibold tracking-wide text-severity-soft uppercase">
        Mock data
      </p>
      <h1 className="mt-4 text-2xl font-semibold tracking-tight">Evidence components</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        Fictional brands, for checking SeverityBadge and EvidenceViewer. Click a badge to open
        its evidence.
      </p>
      <ul className="mt-8 divide-y divide-border rounded-xl border border-border bg-card">
        {MOCK_EXPOSURES.map(({ exposure, severity }) => (
          <li key={exposure.id} className="flex items-center justify-between gap-4 px-5 py-3">
            <div>
              <p className="text-sm font-medium">{exposure.brand}</p>
              <p className="text-sm text-muted-foreground">
                {EXPOSURE_TYPE_LABEL[exposure.exposure_type]} · {formatPostedAt(exposure.posted_at)}
              </p>
            </div>
            <SeverityBadge exposure={exposure} severity={severity} />
          </li>
        ))}
      </ul>
    </main>
  );
}
