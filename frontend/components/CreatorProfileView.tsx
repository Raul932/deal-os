import type { ReactNode } from "react";
import { io } from "next/cache";
import { notFound } from "next/navigation";
import { cn } from "cn";
import { ApiError, unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { categoryLabel } from "@/lib/creator-pricing";
import {
  exposureBadge,
  isUnknownOrgError,
  formatEngagement,
  formatViews,
  loadErrorMessage,
  parseCreatorId,
  timeline,
  type Cooldown,
  type CreatorProfile,
} from "@/lib/creators";
import { formatPostedAt, type Exposure } from "@/lib/exposure";
import type { Entity } from "@/lib/setup";
import { AudienceSection } from "./AudienceSection";
import { CreatorAvatar } from "./CreatorAvatar";
import { CreatorDetailsDialog } from "./CreatorDetailsDialog";
import { CreatorPricingEditor } from "./CreatorPricingEditor";
import { LedgerBadge } from "./LedgerBadge";
import { LoadError } from "./LoadError";

const PLATFORM_LABEL: Record<Exposure["platform"], string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

/** One creator's profile from `GET /api/creators/{creator_id}`: metrics, cooldowns, ledger. */
export async function CreatorProfileView({ params }: { params: Promise<{ id: string }> }) {
  const creatorId = parseCreatorId((await params).id);
  if (creatorId === null) notFound();
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();

  let profile: CreatorProfile | null = null;
  let failure: unknown = null;
  const profileLoad = unwrap(
    serverApi.GET("/api/creators/{creator_id}", { params: { path: { creator_id: creatorId } } }),
  );
  // The agencies only feed the "Edit details" dialog: without them the profile still shows.
  const entitiesLoad = unwrap(serverApi.GET("/api/entities")).catch((): Entity[] => []);
  try {
    profile = await profileLoad;
  } catch (error) {
    failure = error;
  }
  const entities = await entitiesLoad;
  // notFound() throws, so it is called outside the catch.
  if (failure instanceof ApiError && failure.status === 404 && !isUnknownOrgError(failure)) notFound();
  if (!profile) return <LoadError message={loadErrorMessage(failure)} />;

  const { creator, metrics, cooldowns, exposures } = profile;
  return (
    <div className="flex flex-col gap-8">
      <header className="flex items-center gap-4">
        <CreatorAvatar
          name={creator.name}
          src={creator.avatar_url}
          size="lg"
          className="size-16 rounded-2xl"
        />
        <div className="flex min-w-0 flex-col gap-1">
          <h1 id="creator-name" className="text-2xl font-semibold">
            {creator.name}
          </h1>
          <p className="text-sm text-muted-foreground">
            {[creator.entity_name, creator.is_roster ? "Roster" : "Market creator"]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <Handles handles={creator.handles} />
        </div>
        <div data-slot="profile-actions" className="ml-auto self-start">
          <CreatorDetailsDialog creator={creator} entities={entities} />
        </div>
      </header>

      <section aria-labelledby="pricing">
        <CreatorPricingEditor
          creator={creator}
          initial={profile.pricing}
          title={
            <h2 id="pricing" className="font-semibold">
              Pricing
            </h2>
          }
        />
      </section>

      <section aria-labelledby="metrics" className="flex flex-col gap-4">
        <h2 id="metrics" className="sr-only">
          Metrics
        </h2>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Metric caption="Median views" value={formatViews(metrics.median_views_10)} />
          <Metric caption="Comments / view" value={formatEngagement(metrics.comments_to_views)} />
          <Metric
            caption="Posts / week"
            value={metrics.posts_per_week == null ? "—" : String(metrics.posts_per_week)}
          />
          <Metric caption="Items indexed" value={String(metrics.content_items_count)} />
        </dl>
        {creator.content_profile && (
          <section aria-labelledby="content-profile">
            <h2 id="content-profile" className="sr-only">
              Content profile
            </h2>
            <p className="text-sm leading-relaxed text-pretty text-muted-foreground">
              {creator.content_profile}
            </p>
          </section>
        )}
      </section>

      <AudienceSection audience={profile.verified_audience ?? profile.estimated_audience ?? null} />

      {cooldowns.length > 0 && (
        <Region id="cooldowns" title="Active cooldowns" className="gap-2">
          <CooldownList cooldowns={cooldowns} />
        </Region>
      )}

      <Region id="timeline" title="Exposure timeline">
        {exposures.length === 0 ? (
          <p className="text-sm text-muted-foreground">No brand exposures in the ledger.</p>
        ) : (
          <ol aria-labelledby="timeline" className="flex flex-col divide-y divide-border">
            {timeline(exposures).map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 py-4">
                <time dateTime={e.posted_at} className="w-28 text-sm text-muted-foreground tabular-nums">
                  {formatPostedAt(e.posted_at)}
                </time>
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <p className="font-medium">
                    {e.brand}{" "}
                    <span className="text-sm font-normal text-muted-foreground">
                      {e.category} · {PLATFORM_LABEL[e.platform]}
                    </span>
                  </p>
                  {e.matched_text && (
                    <p className="truncate text-sm italic text-muted-foreground">
                      “{e.matched_text}”
                    </p>
                  )}
                </div>
                <LedgerBadge exposure={e} spec={exposureBadge(e, cooldowns)} />
              </li>
            ))}
          </ol>
        )}
      </Region>
    </div>
  );
}

function Region({
  id,
  title,
  className,
  children,
}: {
  id: string;
  title: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className={cn("flex flex-col gap-3", className)}>
      <h2 id={id} className="font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Metric({ caption, value }: { caption: string; value: string }) {
  return (
    <div className="flex flex-col-reverse">
      <dt className="text-xs text-muted-foreground">{caption}</dt>
      <dd className="num text-xl font-semibold">{value}</dd>
    </div>
  );
}

/** One amber line per active cooldown, as v0. */
function CooldownList({ cooldowns }: { cooldowns: Cooldown[] }) {
  return (
    <ul className="flex flex-col gap-2">
      {cooldowns.map((c) => (
        <li
          key={`${c.brand}-${c.exposure_id ?? c.started_at}`}
          className="num rounded-lg bg-warn/10 p-3 text-sm text-warn"
        >
          {[
            c.brand,
            categoryLabel(c.category),
            `ends ${formatPostedAt(c.ends_at)}`,
            c.days_left <= 0
              ? "ends today"
              : `${c.days_left} ${c.days_left === 1 ? "day" : "days"} left`,
          ].join(" · ")}
        </li>
      ))}
    </ul>
  );
}

function Handles({ handles }: { handles: CreatorProfile["creator"]["handles"] }) {
  const links = [
    handles.youtube_handle && {
      label: `YouTube ${handles.youtube_handle}`,
      href: `https://www.youtube.com/${atHandle(handles.youtube_handle)}`,
    },
    handles.tiktok_handle && {
      label: `TikTok ${handles.tiktok_handle}`,
      href: `https://www.tiktok.com/${atHandle(handles.tiktok_handle)}`,
    },
  ].filter((link): link is { label: string; href: string } => Boolean(link));
  if (links.length === 0) return null;
  return (
    <ul className="num flex flex-wrap gap-x-1 text-xs text-muted-foreground [&>li+li]:before:mr-1 [&>li+li]:before:content-['·']">
      {links.map((link) => (
        <li key={link.href}>
          <a
            href={link.href}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-sm underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {link.label}
          </a>
        </li>
      ))}
    </ul>
  );
}

function atHandle(handle: string): string {
  return `@${encodeURIComponent(handle.replace(/^@/, ""))}`;
}
