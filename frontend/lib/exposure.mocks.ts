import type { Exposure } from "./exposure";

// MOCK DATA for /dev/evidence only. Brands are fictional; the video is
// Blender's open movie "Big Buck Bunny". Never show these as live data.
export const MOCK_EXPOSURES: Exposure[] = [
  {
    id: "mock-hard",
    brand: "Northwind Cola",
    exposureType: "Paid",
    postedAt: "2026-11-03",
    matchedText: "Grab a cold Northwind Cola, link in the description",
    url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=83s",
    severity: "hard_block",
    media: { kind: "youtube", videoId: "aqz-KE-bpKQ", startSeconds: 83.7 },
  },
  {
    id: "mock-soft",
    brand: "Fizzline Energy",
    exposureType: "Organic",
    postedAt: "2026-10-21",
    matchedText: "honestly Fizzline got me through this edit",
    url: "https://www.tiktok.com/@mock/video/0000000000000000000",
    severity: "soft_warning",
    media: { kind: "image", src: "/mock/cover.svg", alt: "Mock TikTok cover frame" },
  },
  {
    id: "mock-clean",
    brand: "Harbor Telecom",
    exposureType: "None found",
    postedAt: "2026-12-01",
    matchedText: "No competitor mentions in the last 10 posts",
    url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
    severity: "clean",
    media: { kind: "youtube", videoId: "aqz-KE-bpKQ", startSeconds: 0 },
  },
  {
    id: "mock-prior",
    brand: "Sunpeak Snacks",
    exposureType: "Paid",
    postedAt: "2026-06-14",
    matchedText: "Sunpeak Snacks x our summer tour",
    url: "https://www.tiktok.com/@mock/video/0000000000000000001",
    severity: "prior_partner",
    media: { kind: "image", src: "/mock/cover.svg", alt: "Mock TikTok cover frame" },
  },
];
