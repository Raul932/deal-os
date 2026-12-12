// Origins the YouTube embed needs first: the player page, its scripts and the thumbnails.
export const YOUTUBE_ORIGINS = [
  "https://www.youtube-nocookie.com",
  "https://www.youtube.com",
  "https://i.ytimg.com",
] as const;

/** Opens the connections to YouTube early (e.g. on hover) so the embed starts faster. Idempotent. */
export function preconnectYouTube(): void {
  for (const origin of YOUTUBE_ORIGINS) {
    if (document.head.querySelector(`link[rel="preconnect"][href="${origin}"]`)) continue;
    const link = document.createElement("link");
    link.rel = "preconnect";
    link.href = origin;
    link.crossOrigin = "";
    document.head.append(link);
  }
}
