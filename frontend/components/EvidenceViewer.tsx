"use client";

import { useRef, useState, type MouseEvent } from "react";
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

/** An Instagram or TikTok story stays up for 24 hours. */
const STORY_LIFETIME_MS = 24 * 60 * 60 * 1000;

export interface EvidenceViewerProps {
  exposure: Exposure;
  /** The dialog description: a severity label, or a ledger label on the Creators screens. */
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function EvidenceViewer({ exposure, label, open, onOpenChange }: EvidenceViewerProps) {
  const media = exposureMedia(exposure);
  return (
    <Dialog open={open} onOpenChange={(next) => onOpenChange(next)}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{exposure.brand}</DialogTitle>
          <DialogDescription>{label}</DialogDescription>
        </DialogHeader>

        {media.kind === "youtube" ? (
          <EvidenceVideo key={exposure.id} videoId={media.videoId} startSeconds={media.startSeconds} />
        ) : media.kind === "none" ? null : (
          // Remounts on every open (the dialog unmounts its content when closed),
          // so zoom always starts off.
          <ZoomableImage key={exposure.id} src={media.src} alt={media.alt} />
        )}

        {exposure.is_story ? (
          <StoryNote exposure={exposure} />
        ) : null}

        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Brand</dt>
          <dd>{exposure.brand}</dd>
          <dt className="text-muted-foreground">Exposure</dt>
          <dd>{EXPOSURE_TYPE_LABEL[exposure.exposure_type]}</dd>
          <dt className="text-muted-foreground">Posted</dt>
          <dd>{formatPostedAt(exposure.posted_at)}</dd>
          {exposure.matched_text && (
            <>
              <dt className="text-muted-foreground">Matched text</dt>
              <dd className="italic">“{exposure.matched_text}”</dd>
            </>
          )}
        </dl>

        <a
          href={exposure.post_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-11 w-fit items-center gap-2 rounded-lg px-1 text-sm font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          Open original post
          <ExternalLink aria-hidden className="size-4" />
        </a>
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
      className={`block w-full overflow-hidden rounded-lg bg-black outline-none focus-visible:ring-3 focus-visible:ring-ring/50 ${zoomed ? "cursor-zoom-out" : "cursor-zoom-in"}`}
    >
      {/* Evidence images come from arbitrary hosts; next/image would need each one allow-listed. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        ref={imgRef}
        src={src}
        alt={alt}
        className="mx-auto max-h-[50dvh] w-auto transition-transform duration-200 motion-reduce:transition-none"
        style={{ transform: zoomed ? "scale(2)" : "none", transformOrigin: origin }}
      />
    </button>
  );
}

function EvidenceVideo({ videoId, startSeconds }: { videoId: string; startSeconds: number }) {
  const [loaded, setLoaded] = useState(false);

  return (
    <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-black">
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
