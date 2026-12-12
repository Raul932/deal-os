"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "cn";
import { initials } from "@/lib/creators";

const SIZES = { sm: "size-8 text-xs", md: "size-12 text-base", lg: "size-20 text-2xl" } as const;

/** The creator's avatar, or their initials when there is none or it fails to load. */
export function CreatorAvatar({
  name,
  src,
  size,
}: {
  name: string;
  src: string | null | undefined;
  size: keyof typeof SIZES;
}) {
  const [failed, setFailed] = useState(false);
  const img = useRef<HTMLImageElement>(null);
  // The server-rendered <img> can fail before React hydrates, so its error event is missed.
  useEffect(() => {
    const el = img.current;
    if (el?.complete && el.naturalWidth === 0) setFailed(true);
  }, [src]);
  const box = cn("shrink-0 rounded-full", SIZES[size]);

  if (src && !failed) {
    return (
      // Avatars come from platform CDNs; next/image would need each host allow-listed.
      // eslint-disable-next-line @next/next/no-img-element
      <img ref={img} src={src} alt="" onError={() => setFailed(true)} className={cn(box, "object-cover")} />
    );
  }
  return (
    <span
      aria-hidden
      className={cn(box, "flex items-center justify-center bg-muted font-semibold text-foreground")}
    >
      {initials(name)}
    </span>
  );
}
