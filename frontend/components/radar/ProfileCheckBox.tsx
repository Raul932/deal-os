import { ImageIcon } from "lucide-react";
import type { ReactNode } from "react";
import {
  adFriendlyLabel,
  checkedOn,
  contentStyleLabel,
  formatFollowers,
  formatMedianViews,
  formatRatio,
  mediaUrl,
  VERDICT_LABEL,
  type ProfileCheck,
} from "@/lib/prospects";

const KIND_LABEL: Record<NonNullable<ProfileCheck["account_kind"]>, string> = {
  person: "A person",
  brand: "A brand",
  fan_page: "A fan page",
  repost_page: "A repost page",
  unclear: "Unclear",
};

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid gap-x-3 sm:grid-cols-[10rem_1fr]">
      <dt className="text-muted-foreground">{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** What the Chrome profile check saw. A null fact is unknown and is left out, never shown as 0. */
export function ProfileCheckBox({ check: c }: { check: ProfileCheck }) {
  const kind = c.account_kind ?? null;
  const style = contentStyleLabel(c.content_style);
  const why =
    c.verdict !== "confirmed" && c.reasons.length > 0 ? `Why ${VERDICT_LABEL[c.verdict].toLowerCase()}` : null;
  return (
    <section aria-label="Profile check" className="flex flex-col gap-2 rounded-lg bg-muted/50 p-3 text-sm">
      <h4 className="font-medium">
        Profile check <span className="font-normal text-muted-foreground">{`· ${checkedOn(c.checked_at)}`}</span>
      </h4>
      {why && (
        <div className="flex flex-col gap-1">
          <p aria-hidden className="text-muted-foreground">
            {why}
          </p>
          <ul aria-label={why} className="list-disc pl-5">
            {c.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}
      <dl className="flex flex-col gap-1.5">
        {c.followers_seen != null && (
          <Fact term="Profile shows">
            <span className="tabular-nums">{formatFollowers(c.followers_seen)}</span>
          </Fact>
        )}
        {c.posts_30d != null && (
          <Fact term="Posts, last 30 days">
            <span className="tabular-nums">{c.posts_30d}</span>
          </Fact>
        )}
        {c.median_views != null && (
          <Fact term="Median views">
            <span className="tabular-nums">{formatMedianViews(c.median_views)}</span>
          </Fact>
        )}
        {c.views_ratio != null && (
          <Fact term="Views per follower">
            <span className="tabular-nums">{formatRatio(c.views_ratio)}</span>
          </Fact>
        )}
        {kind && (
          <Fact term="Account">
            {KIND_LABEL[kind]}
            {c.account_kind_reason && <span className="block text-muted-foreground">{c.account_kind_reason}</span>}
          </Fact>
        )}
        {c.romanian_reason && <Fact term="Romanian">{c.romanian_reason}</Fact>}
        {style && (
          <Fact term="Content">
            {style}
            {c.content_style_reason && <span className="block text-muted-foreground">{c.content_style_reason}</span>}
          </Fact>
        )}
        <Fact term="Ad-friendly">
          {adFriendlyLabel(c.ad_risks)}
          {c.ad_risks_reason && <span className="block text-muted-foreground">{c.ad_risks_reason}</span>}
        </Fact>
      </dl>
      <p className="mt-1 text-muted-foreground">From frames and captions, not audio</p>
      {c.screenshot_url && (
        <a
          href={mediaUrl(c.screenshot_url)}
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-11 items-center gap-1 self-start text-primary underline-offset-4 hover:underline focus-visible:underline"
        >
          Screenshot
          <ImageIcon aria-hidden className="size-3.5" />
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
      )}
    </section>
  );
}
