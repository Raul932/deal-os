"use client";

import { useId, useRef, useState, type MouseEvent } from "react";
import { cn } from "cn";
import { ExternalLink, LoaderCircle } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  formatPostedAt,
  youtubeEmbedUrl,
  zoomOrigin,
  youtubeThumbnailUrl,
  EXPOSURE_TYPE_LABEL,
  exposureMedia,
  type Exposure,
} from "@/lib/exposure";
import { Pill, type PillTone } from "./bits";

/** An Instagram or TikTok story stays up for 24 hours. */
const STORY_LIFETIME_MS = 24 * 60 * 60 * 1000;

export interface EvidenceViewerProps {
  exposure: Exposure;
  /** The dialog description, shown as its pill: a severity label, or a ledger label on the Creators screens. */
  label: string;
  /** The pill's and the matched text's colour. */
  tone?: PillTone;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** The matched text's left border per tone, as v0's `EvidenceDialog`. */
const QUOTE_BORDER: Record<PillTone, string> = {
  block: "border-block",
  warn: "border-warn",
  clean: "border-clean",
  primary: "border-primary",
  muted: "border-border",
};

/** "1:23" for 83 seconds. */
function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/**
 * One exposure's evidence in v0's `EvidenceDialog` look: the real video at the second (or the
 * saved image), what was matched and a link to the original post. No media, no box.
 */
export function EvidenceViewer({
  exposure,
  label,
  tone = "muted",
  open,
  onOpenChange,
}: EvidenceViewerProps) {
  const media = exposureMedia(exposure);
  const type = EXPOSURE_TYPE_LABEL[exposure.exposure_type];
  const quoteId = useId();
  return (
    <Dialog open={open} onOpenChange={(next) => onOpenChange(next)}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogDescription className="mb-1 w-fit">
            <Pill tone={tone}>{label}</Pill>
          </DialogDescription>
          <DialogTitle className="text-lg">
            {exposure.brand} · {type}
          </DialogTitle>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          {media.kind !== "none" && (
            <div className="relative aspect-video overflow-hidden rounded-lg bg-surface-2 ring-1 ring-border">
              {media.kind === "youtube" ? (
                <EvidenceVideo key={exposure.id} videoId={media.videoId} startSeconds={media.startSeconds} />
              ) : (
                // Remounts on every open (the dialog unmounts its content when closed),
                // so zoom always starts off.
                <ZoomableImage key={exposure.id} src={media.src} alt={media.alt} />
              )}
            </div>
          )}

          {exposure.is_story ? <StoryNote exposure={exposure} /> : null}

          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            <div>
              <dt className="text-xs text-muted-foreground">Brand</dt>
              <dd className="font-medium">{exposure.brand}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Exposure type</dt>
              <dd className="font-medium">{type}</dd>
            </div>
            {media.kind === "youtube" && (
              <div className="col-span-2">
                <dt className="text-xs text-muted-foreground">YouTube video</dt>
                <dd className="num text-muted-foreground">at {clock(media.startSeconds)}</dd>
              </div>
            )}
            <div>
              <dt className="text-xs text-muted-foreground">Posted</dt>
              <dd className="num">{formatPostedAt(exposure.posted_at)}</dd>
            </div>
          </dl>

          {exposure.matched_text && (
            <figure
              aria-labelledby={quoteId}
              className={cn("rounded-lg border-l-2 bg-surface-2 px-4 py-3", QUOTE_BORDER[tone])}
            >
              <figcaption id={quoteId} className="mb-1 text-xs text-muted-foreground">
                Matched text
              </figcaption>
              <blockquote className="text-sm leading-relaxed">{exposure.matched_text}</blockquote>
            </figure>
          )}

          <a
            href={exposure.post_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex w-fit items-center gap-1.5 rounded-sm text-sm font-medium text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            Open original post
            <ExternalLink aria-hidden className="size-3.5" />
          </a>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Mounted only while the dialog is open, so it never renders on the server: "now" is read
 * once on the client and the first render matches what hydration would see. */
function StoryNote({ exposure }: { exposure: Exposure }) {
  const [now] = useState(() => Date.now());
  const postedMs = exposure.posted_at ? Date.parse(exposure.posted_at) : NaN;
  const expired = Number.isFinite(postedMs) && now - postedMs > STORY_LIFETIME_MS;
  return (
    <p className="text-sm text-muted-foreground">
      {`Story posted ${formatPostedAt(exposure.posted_at)}${
        exposure.captured_at ? `, saved ${formatPostedAt(exposure.captured_at)}` : ""
      }${expired ? "; the original has expired." : "."}`}
    </p>
  );
}

function ZoomableImage({ src, alt }: { src: string; alt: string }) {
  const [zoomed, setZoomed] = useState(false);
  const [origin, setOrigin] = useState("50% 50%");

  const imgRef = useRef<HTMLImageElement>(null);

  function toggle(event: MouseEvent<HTMLButtonElement>) {
    if (!zoomed) {
      // detail is 0 for keyboard-triggered clicks: zoom from the centre.
      const box = imgRef.current?.getBoundingClientRect();
      setOrigin(
        event.detail === 0 || !box
          ? "50% 50%"
          : zoomOrigin(event.clientX, event.clientY, box),
      );
    }
    setZoomed((z) => !z);
  }

  return (
    <button
      type="button"
      aria-label={zoomed ? "Zoom out" : "Zoom in"}
      aria-pressed={zoomed}
      onClick={toggle}
      className={`block size-full overflow-hidden outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset ${zoomed ? "cursor-zoom-out" : "cursor-zoom-in"}`}
    >
      {/* Evidence images come from arbitrary hosts; next/image would need each one allow-listed. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        ref={imgRef}
        src={src}
        alt={alt}
        className="size-full object-contain transition-transform duration-200 motion-reduce:transition-none"
        style={{ transform: zoomed ? "scale(2)" : "none", transformOrigin: origin }}
      />
    </button>
  );
}

function EvidenceVideo({ videoId, startSeconds }: { videoId: string; startSeconds: number }) {
  const [loaded, setLoaded] = useState(false);

  return (
    <div className="absolute inset-0">
      {!loaded && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            data-testid="video-poster"
            src={youtubeThumbnailUrl(videoId)}
            alt=""
            className="absolute inset-0 size-full object-cover opacity-60"
          />
          <div
            role="status"
            className="absolute inset-0 flex items-center justify-center gap-2 text-sm font-medium text-white"
          >
            <LoaderCircle aria-hidden className="size-5 animate-spin motion-reduce:animate-none" />
            Loading video
          </div>
        </>
      )}
      <iframe
        title="Evidence video"
        src={youtubeEmbedUrl(videoId, startSeconds)}
        onLoad={() => setLoaded(true)}
        className="absolute inset-0 size-full"
        allow="autoplay; encrypted-media; picture-in-picture"
        allowFullScreen
      />
    </div>
  );
}
