"use client";

import { useState } from "react";
import { cn } from "cn";
import { initials } from "@/lib/creators";

const SIZES = { md: "size-12 text-base", lg: "size-20 text-2xl" } as const;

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
  const box = cn("shrink-0 rounded-full", SIZES[size]);

  if (src && !failed) {
    return (
      // Avatars come from platform CDNs; next/image would need each host allow-listed.
      // eslint-disable-next-line @next/next/no-img-element
      <img src={src} alt="" onError={() => setFailed(true)} className={cn(box, "object-cover")} />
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
