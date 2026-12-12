import type { components } from "./types";

export type Prospect = components["schemas"]["Prospect"];
export type ProspectReason = components["schemas"]["ProspectReason"];
export type ProspectDiscovery = components["schemas"]["ProspectDiscovery"];
export type ProspectFilter = "all" | "shortlisted";

export const PLATFORM_LABEL: Record<Prospect["platform"], string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
};

function compact(n: number, divisor: number, suffix: string): string {
  // One decimal, dropped when it is 0: 42_000 → "42k", 42_100 → "42.1k".
  const value = Math.floor((n / divisor) * 10) / 10;
  return `${Number.isInteger(value) ? value.toFixed(0) : value.toFixed(1)}${suffix}`;
}

/** "42.1k followers"; null is an unknown count, never shown as 0. */
export function formatFollowers(n: number | null | undefined): string {
  if (n == null) return "Followers unknown";
  if (n >= 1_000_000) return `${compact(n, 1_000_000, "M")} followers`;
  if (n >= 1_000) return `${compact(n, 1_000, "k")} followers`;
  return `${n} ${n === 1 ? "follower" : "followers"}`;
}

/** How a found-via reason reads: the hashtag, the query and its platform, or the chart. */
export function reasonLabel(r: ProspectReason): string {
  switch (r.source) {
    case "tiktok_hashtag":
      return `#${r.subject}`;
    case "tiktok_search":
      return `“${r.subject}” on TikTok`;
    case "youtube_search":
      return `“${r.subject}” on YouTube`;
    case "youtube_trending":
      return "YouTube trending";
    case "influencers_club":
      return "Influencers.club: fastest growing";
  }
}

/** The profile on the platform the prospect was found on; null with no handle or id. */
export function profileUrl(p: Prospect): string | null {
  const { tiktok_handle, youtube_handle, youtube_channel_id } = p.handles;
  if (p.platform === "tiktok" && tiktok_handle) {
    return `https://www.tiktok.com/@${tiktok_handle.replace(/^@/, "")}`;
  }
  if (youtube_handle) return `https://www.youtube.com/@${youtube_handle.replace(/^@/, "")}`;
  if (youtube_channel_id) return `https://www.youtube.com/channel/${youtube_channel_id}`;
  if (tiktok_handle) return `https://www.tiktok.com/@${tiktok_handle.replace(/^@/, "")}`;
  return null;
}

export function discoverySummary(d: ProspectDiscovery): string {
  return `${d.new_prospects} new, ${d.seen_again} seen again, ${d.skipped_known} already tracked`;
}

export type ReasonGroup = { key: string; label: string; url: string; posts: number };

/** One entry per source and subject: reasons come newest first, so each links its newest post. */
export function groupReasons(reasons: ProspectReason[]): ReasonGroup[] {
  const groups = new Map<string, ReasonGroup>();
  for (const r of reasons) {
    const key = `${r.source}\u0000${r.subject}`;
    const group = groups.get(key);
    if (group) group.posts += 1;
    else groups.set(key, {
        key: `${key}\u0000${r.evidence_url}`,
        label: reasonLabel(r),
        url: r.evidence_url,
        posts: 1,
      });
  }
  return [...groups.values()];
}
