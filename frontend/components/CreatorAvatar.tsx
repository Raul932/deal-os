"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "cn";
import { initials } from "@/lib/creators";
import { mediaUrl } from "@/lib/prospects";

const SIZES = { sm: "size-8 text-xs", md: "size-12 text-base", lg: "size-20 text-2xl" } as const;

/**
 * The creator's own picture, or their initials on a tinted tile when there is none or it fails
 * to load: never a stand-in face. A stored picture ("/media/avatars/…") is served by the
 * backend; a platform URL is used as given. `className` comes last, so a caller can ask for
 * `rounded-xl`.
 */
export function CreatorAvatar({
  name,
  src,
  size,
  className,
}: {
  name: string;
  src: string | null | undefined;
  size: keyof typeof SIZES;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const img = useRef<HTMLImageElement>(null);
  // The server-rendered <img> can fail before React hydrates, so its error event is missed.
  useEffect(() => {
    const el = img.current;
    if (el?.complete && el.naturalWidth === 0) setFailed(true);
  }, [src]);
  const box = cn("shrink-0 rounded-full ring-1 ring-border", SIZES[size]);

  if (src && !failed) {
    return (
      // Avatars come from the backend or platform CDNs; next/image would need each host allow-listed.
      // eslint-disable-next-line @next/next/no-img-element
      <img
        ref={img}
        src={mediaUrl(src)}
        alt=""
        onError={() => setFailed(true)}
        className={cn(box, "object-cover", className)}
      />
    );
  }
  return (
    <span
      aria-hidden
      className={cn(
        box,
        "flex items-center justify-center bg-surface-2 font-semibold text-foreground",
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
