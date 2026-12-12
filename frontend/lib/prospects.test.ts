import { describe, expect, it } from "vitest";
import {
  discoverySummary,
  groupReasons,
  formatFollowers,
  profileUrl,
  reasonLabel,
  type Prospect,
  type ProspectReason,
} from "./prospects";

const reason = (source: ProspectReason["source"], subject: string): ProspectReason => ({
  source,
  subject,
  evidence_url: "https://example.com/p",
  seen_on: "2026-12-12",
});

const prospect = (handles: Partial<Prospect["handles"]>, platform: Prospect["platform"]): Prospect => ({
  id: 1,
  name: "Ana",
  platform,
  handles: {
    youtube_channel_id: null,
    youtube_handle: null,
    tiktok_handle: null,
    instagram_handle: null,
    ...handles,
  },
  status: "new",
  romanian_by: "country",
  first_seen: "2026-12-12",
  last_seen: "2026-12-12",
  reasons: [],
});

describe("formatFollowers", () => {
  it.each([
    [950, "950 followers"],
    [1, "1 follower"],
    [42_100, "42.1k followers"],
    [42_000, "42k followers"],
    [1_234_567, "1.2M followers"],
    [null, "Followers unknown"],
  ])("%s → %s", (n, text) => {
    expect(formatFollowers(n)).toBe(text);
  });
});

describe("reasonLabel", () => {
  it("names each source the way people search", () => {
    expect(reasonLabel(reason("tiktok_hashtag", "romania"))).toBe("#romania");
    expect(reasonLabel(reason("tiktok_search", "vlog romania"))).toBe("“vlog romania” on TikTok");
    expect(reasonLabel(reason("youtube_search", "provocare"))).toBe("“provocare” on YouTube");
    expect(reasonLabel(reason("youtube_trending", "trending"))).toBe("YouTube trending");
    expect(reasonLabel(reason("influencers_club", "Romania, 1k-100k, fastest growing"))).toBe(
      "Influencers.club: fastest growing",
    );
  });
});

describe("profileUrl", () => {
  it("links the platform the prospect was found on", () => {
    expect(profileUrl(prospect({ tiktok_handle: "@ana" }, "tiktok"))).toBe("https://www.tiktok.com/@ana");
    expect(profileUrl(prospect({ youtube_handle: "@ana" }, "youtube"))).toBe("https://www.youtube.com/@ana");
    expect(profileUrl(prospect({ youtube_channel_id: "UC1" }, "youtube"))).toBe(
      "https://www.youtube.com/channel/UC1",
    );
    expect(profileUrl(prospect({}, "youtube"))).toBeNull();
  });
});

describe("discoverySummary", () => {
  it("counts what the run found", () => {
    const d = { new_prospects: 3, seen_again: 10, skipped_known: 2, notes: [], prospects: [] };
    expect(discoverySummary(d)).toBe("3 new, 10 seen again, 2 already tracked");
    expect(discoverySummary({ ...d, new_prospects: 1, seen_again: 0, skipped_known: 0 })).toBe(
      "1 new, 0 seen again, 0 already tracked",
    );
  });
});

describe("groupReasons", () => {
  it("shows each source and subject once, linking the newest post, with a post count", () => {
    const newest = { ...reason("tiktok_hashtag", "romania"), evidence_url: "https://example.com/new" };
    const older = { ...reason("tiktok_hashtag", "romania"), evidence_url: "https://example.com/old" };
    const other = reason("youtube_trending", "trending");
    expect(groupReasons([newest, other, older])).toEqual([
      { key: expect.any(String), label: "#romania", url: "https://example.com/new", posts: 2 },
      { key: expect.any(String), label: "YouTube trending", url: "https://example.com/p", posts: 1 },
    ]);
  });

  it("gives groups that share a url different keys", () => {
    const a = { ...reason("tiktok_hashtag", "romania"), evidence_url: "https://example.com/same" };
    const b = { ...reason("tiktok_search", "vlog romania"), evidence_url: "https://example.com/same" };
    const keys = groupReasons([a, b]).map((g) => g.key);
    expect(new Set(keys).size).toBe(2);
  });
});
