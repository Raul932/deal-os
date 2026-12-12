import {
  CircleCheck,
  Handshake,
  OctagonX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";

// Component-level shape until the backend exposure schema lands in contracts/;
// then this is replaced by the generated type.

export type Severity = "hard_block" | "soft_warning" | "clean" | "prior_partner";

export type ExposureMedia =
  | { kind: "youtube"; videoId: string; startSeconds: number }
  | { kind: "image"; src: string; alt: string };

export interface Exposure {
  id: string;
  brand: string;
  /** e.g. "Paid", "Organic" */
  exposureType: string;
  /** ISO date */
  postedAt: string;
  matchedText: string;
  url: string;
  severity: Severity;
  media: ExposureMedia;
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
  const start = Math.max(0, Math.floor(startSeconds));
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
