import type { Exposure, Severity } from "./exposure";

// MOCK DATA for /dev/evidence only. Brands are fictional; the video is
// Blender's open movie "Big Buck Bunny". Never show these as live data.
// Typed from the generated contract `Exposure`; severity comes from the containing `Finding`.
export const MOCK_EXPOSURES: { severity: Severity; exposure: Exposure }[] = [
  {
    severity: "hard_block",
    exposure: {
      id: 1,
      creator_id: 1,
      creator_name: "Mock Creator",
      brand: "Northwind Cola",
      category: "beverage",
      exposure_type: "paid_ad",
      platform: "youtube",
      post_url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=83s",
      external_id: "aqz-KE-bpKQ",
      posted_at: "2026-11-03T12:00:00Z",
      timestamp_sec: 83,
      evidence_url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=83s",
      matched_text: "Grab a cold Northwind Cola, link in the description",
    },
  },
  {
    severity: "soft_warning",
    exposure: {
      id: 2,
      creator_id: 1,
      creator_name: "Mock Creator",
      brand: "Fizzline Energy",
      category: "beverage",
      exposure_type: "organic_visual",
      platform: "tiktok",
      post_url: "https://www.tiktok.com/@mock/video/0000000000000000000",
      posted_at: "2026-10-21T12:00:00Z",
      evidence_url: "https://www.tiktok.com/@mock/video/0000000000000000000",
      evidence_frame_url: "/mock/cover.svg",
      matched_text: "honestly Fizzline got me through this edit",
    },
  },
  {
    severity: "clean",
    exposure: {
      id: 3,
      creator_id: 1,
      creator_name: "Mock Creator",
      brand: "Harbor Telecom",
      category: "telecom",
      exposure_type: "audio_mention",
      platform: "youtube",
      post_url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
      external_id: "aqz-KE-bpKQ",
      posted_at: "2026-12-01T12:00:00Z",
      evidence_url: "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
      matched_text: "No competitor mentions in the last 10 posts",
    },
  },
  {
    severity: "prior_partner",
    exposure: {
      id: 4,
      creator_id: 1,
      creator_name: "Mock Creator",
      brand: "Sunpeak Snacks",
      category: "food",
      exposure_type: "paid_ad",
      platform: "tiktok",
      post_url: "https://www.tiktok.com/@mock/video/0000000000000000001",
      posted_at: "2026-06-14T12:00:00Z",
      evidence_url: "https://www.tiktok.com/@mock/video/0000000000000000001",
      evidence_frame_url: "/mock/cover.svg",
      matched_text: "Sunpeak Snacks x our summer tour",
    },
  },
];
