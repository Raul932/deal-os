import {
  CircleCheck,
  Handshake,
  OctagonX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";

import type { components } from "./types";

/** The contract's `Exposure` (backend/app/models/schemas.py), generated into lib/types.ts. */
export type Exposure = components["schemas"]["Exposure"];
export type ExposureType = Exposure["exposure_type"];
/** Severity lives on the containing model (`Finding`), not on `Exposure`. */
export type Severity = components["schemas"]["Finding"]["severity"];

export type ExposureMedia =
  | { kind: "youtube"; videoId: string; startSeconds: number }
  | { kind: "image"; src: string; alt: string }
  | { kind: "none" };

export const EXPOSURE_TYPE_LABEL: Record<ExposureType, string> = {
  paid_ad: "Paid ad",
  organic_visual: "Organic visual",
  audio_mention: "Audio mention",
  safety_risk: "Safety risk",
};

function youtubeVideoId(exposure: Exposure): string | null {
  if (exposure.external_id) return exposure.external_id;
  try {
    const url = new URL(exposure.post_url);
    if (url.hostname === "youtu.be") return url.pathname.slice(1) || null;
    return url.searchParams.get("v");
  } catch {
    return null;
  }
}

/**
 * What the evidence viewer shows for an exposure: the YouTube video from `timestamp_sec`
 * when it is a YouTube post, otherwise the evidence frame. With no frame there is no image:
 * the evidence URL is a page, never an image source.
 */
export function exposureMedia(exposure: Exposure): ExposureMedia {
  const videoId = exposure.platform === "youtube" ? youtubeVideoId(exposure) : null;
  if (videoId) {
    return { kind: "youtube", videoId, startSeconds: exposure.timestamp_sec ?? 0 };
  }
  if (!exposure.evidence_frame_url) return { kind: "none" };
  return {
    kind: "image",
    src: exposure.evidence_frame_url,
    alt: `Evidence from the ${exposure.brand} post`,
  };
}

export type SeverityTone = "hard" | "soft" | "clean";

export const SEVERITY_META: Record<
  Severity,
  { label: string; tone: SeverityTone; icon: LucideIcon; description: string }
> = {
  hard_block: {
    label: "Hard Block",
    tone: "hard",
    icon: OctagonX,
    description: "Paid post for a competitor, still inside the cooldown",
  },
  soft_warning: {
    label: "Soft Warning",
    tone: "soft",
    icon: TriangleAlert,
    description: "Organic mention of a competitor",
  },
  clean: {
    label: "Clean",
    tone: "clean",
    icon: CircleCheck,
    description: "No competitor exposure found",
  },
  prior_partner: {
    label: "Prior partner",
    tone: "clean",
    icon: Handshake,
    description: "Has worked with this brand before",
  },
};

export function youtubeEmbedUrl(videoId: string, startSeconds: number): string {
  const start = Number.isFinite(startSeconds) ? Math.max(0, Math.floor(startSeconds)) : 0;
  return `https://www.youtube-nocookie.com/embed/${encodeURIComponent(videoId)}?start=${start}&autoplay=1`;
}

const DATE_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

export function formatPostedAt(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : DATE_FORMAT.format(date);
}

export function youtubeThumbnailUrl(videoId: string): string {
  return `https://i.ytimg.com/vi/${encodeURIComponent(videoId)}/hqdefault.jpg`;
}

/** CSS transform-origin for a click inside `box`, clamped to the box (0-100%). */
export function zoomOrigin(
  clientX: number,
  clientY: number,
  box: { left: number; top: number; width: number; height: number },
): string {
  if (box.width <= 0 || box.height <= 0) return "50% 50%";
  const pct = (v: number) => Math.min(100, Math.max(0, v));
  const x = pct(((clientX - box.left) / box.width) * 100);
  const y = pct(((clientY - box.top) / box.height) * 100);
  return `${x}% ${y}%`;
}
