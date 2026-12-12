import { ExternalLink, Star } from "lucide-react";
import {
  formatFollowers,
  groupReasons,
  PLATFORM_LABEL,
  profileUrl,
  type Prospect,
} from "@/lib/prospects";
import { ProspectActions } from "./ProspectActions";

/** One new creator discovery found: who, where, how big, and the posts that found them. */
export function ProspectCard({ prospect: p }: { prospect: Prospect }) {
  const url = profileUrl(p);
  const handle = p.platform === "tiktok" ? p.handles.tiktok_handle : p.handles.youtube_handle;
  const shortlisted = p.status === "shortlisted";
  return (
    <li className="flex flex-col gap-3 rounded-lg border border-border bg-background p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">{p.name}</h3>
        {shortlisted && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-secondary px-2.5 py-0.5 text-sm font-medium text-secondary-foreground">
            <Star aria-hidden className="size-3.5" />
            Shortlisted
          </span>
        )}
      </div>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <span>{PLATFORM_LABEL[p.platform]}</span>
        {url && (
          <a
            href={url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center gap-1 underline-offset-4 hover:underline focus-visible:underline"
          >
            {handle ?? "Profile"}
            <ExternalLink aria-hidden className="size-3.5" />
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        )}
        <span className="tabular-nums">{formatFollowers(p.followers)}</span>
        <span>
          {p.romanian_by === "country" ? "Romanian (confirmed by country)" : "Romanian (estimated from language)"}
        </span>
      </p>
      {shortlisted && p.note && <p className="text-sm">{p.note}</p>}
      <div className="flex flex-col gap-1">
        <h4 className="text-sm font-medium">Found via</h4>
        <ul className="flex flex-wrap gap-x-3 gap-y-1 text-sm">
          {groupReasons(p.reasons).map((g) => (
            <li key={g.key}>
              <a
                href={g.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex min-h-11 items-center gap-1 text-primary underline-offset-4 hover:underline focus-visible:underline"
              >
                {g.label}
                {g.posts > 1 && <span className="text-muted-foreground tabular-nums">{`· ${g.posts} posts`}</span>}
                <ExternalLink aria-hidden className="size-3.5" />
                <span className="sr-only"> (opens the newest post in a new tab)</span>
              </a>
            </li>
          ))}
        </ul>
      </div>
      <ProspectActions id={p.id} name={p.name} shortlisted={shortlisted} />
    </li>
  );
}
