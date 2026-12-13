import { describe, expect, it } from "vitest";
import { formatPostedAt } from "./exposure";
import {
  adFriendlyLabel,
  checkedOn,
  checkProgress,
  contentStyleLabel,
  discoverySummary,
  formatRatio,
  foundBy,
  groupReasons,
  formatFollowers,
  formatMedianViews,
  growthLine,
  mediaUrl,
  profileUrl,
  prospectHandle,
  reasonLabel,
  sourceCount,
  splitProspects,
  VERDICT_LABEL,
  verdictOf,
  type ProfileCheck,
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

describe("formatMedianViews", () => {
  it.each([
    [1500, "1.5k views"],
    [1, "1 view"],
    [950, "950 views"],
    [2_400_000, "2.4M views"],
  ])("%s → %s", (n, text) => {
    expect(formatMedianViews(n)).toBe(text);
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

const check = (verdict: ProfileCheck["verdict"]): ProfileCheck => ({
  verdict,
  checked_at: "2026-12-13T09:30:00Z",
  reasons: [],
});

const withCheck = (
  id: number,
  verdict: ProfileCheck["verdict"] | null,
  status: Prospect["status"] = "new",
): Prospect => ({
  ...prospect({ tiktok_handle: "@ana" }, "tiktok"),
  id,
  status,
  check: verdict ? check(verdict) : null,
});

describe("verdictOf and VERDICT_LABEL", () => {
  it("gives the check's verdict, or unchecked without a check", () => {
    expect(verdictOf(withCheck(1, "confirmed"))).toBe("confirmed");
    expect(verdictOf(withCheck(1, "rejected"))).toBe("rejected");
    expect(verdictOf(withCheck(1, null))).toBe("unchecked");
    expect(verdictOf(prospect({}, "tiktok"))).toBe("unchecked");
  });

  it("uses the fixed badge words", () => {
    expect(VERDICT_LABEL).toEqual({
      confirmed: "Confirmed",
      doubtful: "Doubtful",
      rejected: "Rejected",
      unchecked: "Not checked yet",
    });
  });
});

describe("profileUrl for Instagram", () => {
  it("links instagram.com with a trailing slash", () => {
    expect(profileUrl(prospect({ instagram_handle: "ana" }, "instagram"))).toBe(
      "https://www.instagram.com/ana/",
    );
    expect(profileUrl(prospect({ instagram_handle: "@ana" }, "instagram"))).toBe(
      "https://www.instagram.com/ana/",
    );
  });

  it("keeps the TikTok link for a TikTok prospect that also has Instagram", () => {
    expect(profileUrl(prospect({ tiktok_handle: "@ana", instagram_handle: "ana" }, "tiktok"))).toBe(
      "https://www.tiktok.com/@ana",
    );
  });
});

describe("prospectHandle", () => {
  it("gives @handle for the prospect's own platform", () => {
    expect(prospectHandle(prospect({ tiktok_handle: "@ana" }, "tiktok"))).toBe("@ana");
    expect(prospectHandle(prospect({ youtube_handle: "@ana" }, "youtube"))).toBe("@ana");
    expect(prospectHandle(prospect({ instagram_handle: "ana" }, "instagram"))).toBe("@ana");
  });

  it("is null without a handle on that platform", () => {
    expect(prospectHandle(prospect({ tiktok_handle: "@ana" }, "youtube"))).toBeNull();
    expect(prospectHandle(prospect({}, "instagram"))).toBeNull();
  });
});

describe("sourceCount and foundBy", () => {
  it("counts distinct sources, not reasons", () => {
    const p = {
      ...prospect({}, "tiktok"),
      reasons: [reason("tiktok_hashtag", "a"), reason("tiktok_hashtag", "b"), reason("influencers_club", "c")],
    };
    expect(sourceCount(p)).toBe(2);
    expect(sourceCount(prospect({}, "tiktok"))).toBe(0);
  });

  it("reads one source and many sources", () => {
    expect(foundBy(1)).toBe("Found by 1 source");
    expect(foundBy(2)).toBe("Found by 2 sources");
  });
});

describe("growthLine", () => {
  const grown = (growth_pct: number | null, growth_months: number | null = 3): Prospect => ({
    ...prospect({}, "tiktok"),
    growth_pct,
    growth_months,
  });

  it("rounds to a whole percent with a sign", () => {
    expect(growthLine(grown(38.4))).toBe("+38% followers in 3 months · Influencers.club");
    expect(growthLine(grown(2010.51))).toBe("+2011% followers in 3 months · Influencers.club");
  });

  it("prints a negative value with a minus sign", () => {
    expect(growthLine(grown(-12.2))).toBe("−12% followers in 3 months · Influencers.club");
  });

  it("is null when growth is unknown, never +0%", () => {
    expect(growthLine(grown(null))).toBeNull();
    expect(growthLine(prospect({}, "tiktok"))).toBeNull();
  });

  it("reads one month, and leaves the period out when it is unknown", () => {
    expect(growthLine(grown(10, 1))).toBe("+10% followers in 1 month · Influencers.club");
    expect(growthLine(grown(10, null))).toBe("+10% followers · Influencers.club");
  });
});

describe("splitProspects", () => {
  it("drops the dismissed and moves the rejected to their own list", () => {
    const a = withCheck(1, "confirmed");
    const b = withCheck(2, "rejected");
    const c = withCheck(3, null);
    const d = withCheck(4, "rejected", "dismissed");
    const e = withCheck(5, null, "dismissed");
    const { main, rejected } = splitProspects([a, b, c, d, e]);
    expect(main.map((p) => p.id)).toEqual([1, 3]);
    expect(rejected.map((p) => p.id)).toEqual([2]);
  });
});

describe("checkProgress", () => {
  it("counts the checked among the prospects that are not dismissed", () => {
    const ps = [
      withCheck(1, "confirmed"),
      withCheck(2, "rejected"),
      withCheck(3, null),
      withCheck(4, "doubtful", "dismissed"),
    ];
    expect(checkProgress(ps)).toEqual({ checked: 2, total: 3 });
    expect(checkProgress([])).toEqual({ checked: 0, total: 0 });
  });
});

describe("formatRatio", () => {
  it("gives a percent of followers with one decimal", () => {
    expect(formatRatio(0.0375)).toBe("3.8% of followers");
    expect(formatRatio(0.1262)).toBe("12.6% of followers");
  });
});

describe("mediaUrl", () => {
  it("serves a backend /media path from the backend, and keeps absolute URLs", () => {
    expect(mediaUrl("/media/prospect_checks/x.png")).toMatch(/^https?:\/\/[^/]+\/media\/prospect_checks\/x\.png$/);
    expect(mediaUrl("https://cdn.example.com/x.png")).toBe("https://cdn.example.com/x.png");
  });
});

describe("checkedOn", () => {
  it("keeps the day the session wrote, whatever the offset", () => {
    expect(checkedOn("2026-12-13T01:05:00+02:00")).toBe(formatPostedAt("2026-12-13"));
    expect(checkedOn("2026-12-12T23:30:00Z")).toBe(formatPostedAt("2026-12-12"));
  });
});

describe("contentStyleLabel", () => {
  it("names each content style", () => {
    expect(contentStyleLabel("talks")).toBe("Speaks to camera (seen)");
    expect(contentStyleLabel("performs")).toBe("Performs a skill");
    expect(contentStyleLabel("personal")).toBe("Personal posts");
    expect(contentStyleLabel("edits")).toBe("Edits to music");
    expect(contentStyleLabel("unclear")).toBe("Unclear");
  });

  it("is null when the style was not checked", () => {
    expect(contentStyleLabel(null)).toBeNull();
    expect(contentStyleLabel(undefined)).toBeNull();
  });
});

describe("adFriendlyLabel", () => {
  it("is Yes when the check saw no risk", () => {
    expect(adFriendlyLabel([])).toBe("Yes");
  });

  it("names the risks in readable words", () => {
    expect(adFriendlyLabel(["profanity", "alcohol_tobacco", "dangerous"])).toBe(
      "No: profanity, alcohol or tobacco, dangerous stunts",
    );
    expect(
      adFriendlyLabel([
        "sexual",
        "violence",
        "drugs",
        "gambling",
        "politics",
        "hate",
        "shock",
      ]),
    ).toBe("No: sexual content, violence, drugs, gambling, politics, hate, shock content");
  });

  it("is Not checked when the check did not look", () => {
    expect(adFriendlyLabel(null)).toBe("Not checked");
    expect(adFriendlyLabel(undefined)).toBe("Not checked");
  });
});
