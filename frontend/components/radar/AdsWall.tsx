import { ImageOff } from "lucide-react";
import { io } from "next/cache";
import Link from "next/link";
import { LoadError } from "@/components/LoadError";
import {
  adLabel,
  campaignHref,
  categoryLabel,
  filterWall,
  wallCounts,
  wallFilters,
  wallHref,
  type AdWallItem,
  type WallFilter,
} from "@/lib/adWall";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { formatPostedAt } from "@/lib/exposure";
import { PLATFORM_LABEL } from "@/lib/radar";
import { cn } from "@/lib/utils";

const CHIP =
  "inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg px-3 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/**
 * Ads this week (#165): every outside creator's paid post and story of the last 7 days,
 * newest first. A card opens its campaign on the Campaigns tab, where the brand can be pitched.
 */
export async function AdsWall({ filter }: { filter: WallFilter }) {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let all: AdWallItem[];
  try {
    all = await unwrap(serverApi.GET("/api/radar/ads-this-week"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  if (all.length === 0) {
    return (
      <div className="max-w-xl rounded-xl border border-dashed border-border p-6">
        <p className="font-medium">No paid posts or stories from outside creators in the last 7 days.</p>
      </div>
    );
  }

  const shown = filterWall(all, filter);
  const counts = wallCounts(shown);
  const { platforms, categories } = wallFilters(all);

  return (
    <div className="flex flex-col gap-6">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Ads this week" value={counts.ads} />
        <Stat label="Brands" value={counts.brands} />
        <Stat label="Creators" value={counts.creators} />
        <Stat label="Brands with a contact" value={counts.brandsWithContact} />
      </dl>

      <div className="flex flex-col gap-2">
        <FilterGroup
          label="Platform"
          options={platforms}
          active={filter.platform}
          optionLabel={(p) => PLATFORM_LABEL[p] ?? p}
          href={(p) => wallHref({ ...filter, platform: p })}
        />
        <FilterGroup
          label="Category"
          options={categories}
          active={filter.category}
          optionLabel={categoryLabel}
          href={(c) => wallHref({ ...filter, category: c })}
        />
      </div>

      {shown.length === 0 ? (
        <div className="flex max-w-xl flex-wrap items-center gap-x-3 rounded-xl border border-dashed border-border p-6">
          <p className="font-medium">Nothing matches this filter.</p>
          <Link href={wallHref({ platform: "all", category: "all" })} className={cn(CHIP, "underline")}>
            Clear the filters
          </Link>
        </div>
      ) : (
        <ol aria-label="Paid posts and stories, newest first" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {shown.map((item) => (
            <li key={item.exposure.id}>
              <AdCard item={item} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex flex-col gap-1 rounded-xl border border-border bg-card p-4">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function FilterGroup({
  label,
  options,
  active,
  optionLabel,
  href,
}: {
  label: string;
  options: string[];
  active: string;
  optionLabel: (key: string) => string;
  href: (key: string) => string;
}) {
  return (
    <nav aria-label={`Filter by ${label.toLowerCase()}`} className="flex flex-wrap items-center gap-1">
      <span className="w-20 text-sm font-medium">{label}</span>
      {["all", ...options].map((key) => (
        <Link
          key={key}
          href={href(key)}
          aria-current={active === key ? "page" : undefined}
          className={cn(
            CHIP,
            active === key
              ? "bg-secondary font-medium text-secondary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {key === "all" ? "All" : optionLabel(key)}
        </Link>
      ))}
    </nav>
  );
}

function AdCard({ item }: { item: AdWallItem }) {
  const e = item.exposure;
  const label = adLabel(item);
  const platform = PLATFORM_LABEL[e.platform] ?? e.platform;
  const posted = formatPostedAt(e.posted_at);
  const body = (
    <>
      {e.evidence_frame_url ? (
        // Frames are served by the backend's media route; next/image would need it allow-listed.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={e.evidence_frame_url}
          alt={`Screenshot: ${e.creator_name}'s ${label.toLowerCase()} for ${e.brand}`}
          loading="lazy"
          className="aspect-[4/5] w-full rounded-t-xl bg-muted object-cover object-top"
        />
      ) : (
        <div className="flex aspect-[4/5] w-full flex-col items-center justify-center gap-2 rounded-t-xl bg-muted text-sm text-muted-foreground">
          <ImageOff aria-hidden className="size-5" />
          No screenshot
        </div>
      )}
      <div className="flex flex-col gap-1 p-4">
        <h2 className="text-base font-semibold">{e.brand}</h2>
        <p className="text-sm">{e.creator_name}</p>
        <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <span className="rounded-full border border-border px-2.5 py-0.5 font-medium text-foreground">
            {label}
          </span>
          {`${platform} · ${posted}`}
        </p>
        {item.campaign_id == null && (
          <p className="text-sm text-muted-foreground">Not in a campaign yet: run a scan.</p>
        )}
      </div>
    </>
  );
  const box = "flex h-full flex-col rounded-xl border border-border bg-card";

  if (item.campaign_id == null) {
    return <article className={box}>{body}</article>;
  }
  return (
    <Link
      href={campaignHref(item.campaign_id)}
      aria-label={`${e.brand}: ${label.toLowerCase()} by ${e.creator_name} on ${platform}, ${posted}. Open the campaign.`}
      className={cn(
        box,
        "transition-colors hover:border-foreground/40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
      )}
    >
      {body}
    </Link>
  );
}
