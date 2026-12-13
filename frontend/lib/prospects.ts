import { formatPostedAt } from "./exposure";
import { API_BASE_URL } from "./api";
import type { components } from "./types";

export type Prospect = components["schemas"]["Prospect"];
export type ProspectReason = components["schemas"]["ProspectReason"];
export type ProspectDiscovery = components["schemas"]["ProspectDiscovery"];
export type ProfileCheck = components["schemas"]["ProfileCheck"];
export type CheckQueue = components["schemas"]["CheckQueue"];
export type CheckImport = components["schemas"]["CheckImport"];
export type ProspectFilter = "all" | "confirmed" | "shortlisted";
export type Verdict = ProfileCheck["verdict"] | "unchecked";

export const VERDICT_LABEL: Record<Verdict, string> = {
  confirmed: "Confirmed",
  doubtful: "Doubtful",
  rejected: "Rejected",
  unchecked: "Not checked yet",
};

/** The profile check's verdict, or "unchecked" when the prospect has no check yet. */
export function verdictOf(p: Prospect): Verdict {
  return p.check?.verdict ?? "unchecked";
}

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

function count(n: number, one: string, many: string): string {
  if (n >= 1_000_000) return `${compact(n, 1_000_000, "M")} ${many}`;
  if (n >= 1_000) return `${compact(n, 1_000, "k")} ${many}`;
  return `${n} ${n === 1 ? one : many}`;
}

/** "42.1k followers"; null is an unknown count, never shown as 0. */
export function formatFollowers(n: number | null | undefined): string {
  return n == null ? "Followers unknown" : count(n, "follower", "followers");
}

/** "1.5k views", in the same style as the follower count. */
export function formatMedianViews(n: number): string {
  return count(n, "view", "views");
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

const bare = (handle: string) => handle.replace(/^@/, "");

/** The profile on the platform the prospect was found on; null with no handle or id. */
export function profileUrl(p: Prospect): string | null {
  const { tiktok_handle, youtube_handle, youtube_channel_id, instagram_handle } = p.handles;
  if (p.platform === "tiktok" && tiktok_handle) {
    return `https://www.tiktok.com/@${bare(tiktok_handle)}`;
  }
  if (p.platform === "instagram" && instagram_handle) {
    return `https://www.instagram.com/${bare(instagram_handle)}/`;
  }
  if (youtube_handle) return `https://www.youtube.com/@${youtube_handle.replace(/^@/, "")}`;
  if (youtube_channel_id) return `https://www.youtube.com/channel/${youtube_channel_id}`;
  if (tiktok_handle) return `https://www.tiktok.com/@${bare(tiktok_handle)}`;
  if (instagram_handle) return `https://www.instagram.com/${bare(instagram_handle)}/`;
  return null;
}

/** The handle on the prospect's own platform, as "@x" on every platform; null without one. */
export function prospectHandle(p: Prospect): string | null {
  const handle = {
    tiktok: p.handles.tiktok_handle,
    youtube: p.handles.youtube_handle,
    instagram: p.handles.instagram_handle,
  }[p.platform];
  return handle ? `@${bare(handle)}` : null;
}

/** How many different sources found the prospect (not how many posts). */
export function sourceCount(p: Prospect): number {
  return new Set(p.reasons.map((r) => r.source)).size;
}

export function foundBy(n: number): string {
  return `Found by ${n} ${n === 1 ? "source" : "sources"}`;
}

/** "+38% followers in 3 months · Influencers.club"; null when growth is unknown (never +0%). */
export function growthLine(p: Prospect): string | null {
  if (p.growth_pct == null) return null;
  const pct = Math.round(p.growth_pct);
  const signed = pct < 0 ? `\u2212${Math.abs(pct)}%` : `+${pct}%`;
  const months = p.growth_months;
  const period = months == null ? "" : ` in ${months} ${months === 1 ? "month" : "months"}`;
  return `${signed} followers${period} · Influencers.club`;
}

/** Dismissed prospects are dropped; the ones the profile check rejected get their own list. */
export function splitProspects(ps: Prospect[]): { main: Prospect[]; rejected: Prospect[] } {
  const main: Prospect[] = [];
  const rejected: Prospect[] = [];
  for (const p of ps) {
    if (p.status === "dismissed") continue;
    (verdictOf(p) === "rejected" ? rejected : main).push(p);
  }
  return { main, rejected };
}

/** How many of the prospects that are not dismissed have a profile check. */
export function checkProgress(ps: Prospect[]): { checked: number; total: number } {
  const visible = ps.filter((p) => p.status !== "dismissed");
  return { checked: visible.filter((p) => p.check != null).length, total: visible.length };
}

/** Median views as a share of followers: 0.0375 → "3.8% of followers". */
export function formatRatio(r: number): string {
  return `${(r * 100).toFixed(1)}% of followers`;
}

/** A backend media path ("/media/…") is served by the backend, not by Next. */
export function mediaUrl(path: string): string {
  return path.startsWith("/") ? `${API_BASE_URL}${path}` : path;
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

const CONTENT_STYLE_LABEL: Record<NonNullable<ProfileCheck["content_style"]>, string> = {
  talks: "Speaks to camera (seen)",
  performs: "Performs a skill",
  personal: "Personal posts",
  edits: "Edits to music",
  unclear: "Unclear",
};

/** What the check's posts show, or null when the content style was not checked. */
export function contentStyleLabel(style: ProfileCheck["content_style"]): string | null {
  return style ? CONTENT_STYLE_LABEL[style] : null;
}

type AdRisk = NonNullable<ProfileCheck["ad_risks"]>[number];

/** The same words the backend uses in its "Not ad-friendly" reason. */
const AD_RISK_WORD: Record<AdRisk, string> = {
  profanity: "profanity",
  sexual: "sexual content",
  violence: "violence",
  drugs: "drugs",
  alcohol_tobacco: "alcohol or tobacco",
  gambling: "gambling",
  politics: "politics",
  hate: "hate",
  dangerous: "dangerous stunts",
  shock: "shock content",
};

/** "Yes" when the check saw no ad risk, "No: <risks>" when it saw some, "Not checked" when
 * it did not look. */
export function adFriendlyLabel(risks: ProfileCheck["ad_risks"]): string {
  if (risks == null) return "Not checked";
  if (risks.length === 0) return "Yes";
  return `No: ${risks.map((r) => AD_RISK_WORD[r]).join(", ")}`;
}

/** The day of a check as the session wrote it ("2026-12-13T01:05+02:00" is 13 Dec), never
 * shifted to UTC. */
export function checkedOn(iso: string): string {
  return formatPostedAt(iso.slice(0, 10));
}
