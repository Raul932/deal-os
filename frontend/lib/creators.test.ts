import { describe, expect, it } from "vitest";

import { ApiError, BackendUnreachableError } from "./api";
import {
  cardBadges,
  exposureBadge,
  formatEngagement,
  formatViews,
  initials,
  loadErrorMessage,
  parseCreatorId,
  timeline,
  type Cooldown,
} from "./creators";
import type { Exposure } from "./exposure";

function exposure(over: Partial<Exposure> & Pick<Exposure, "id">): Exposure {
  return {
    creator_id: 1,
    creator_name: "Anda",
    brand: "Coca-Cola",
    category: "soft_drinks",
    exposure_type: "paid_ad",
    platform: "youtube",
    post_url: "https://www.youtube.com/watch?v=abc",
    posted_at: "2026-11-02T18:00:00Z",
    evidence_url: "https://www.youtube.com/watch?v=abc",
    ...over,
  };
}

function cooldown(exposure_id: number, days_left: number): Cooldown {
  return {
    creator_id: 1,
    creator_name: "Anda",
    brand: "Coca-Cola",
    category: "soft_drinks",
    started_at: "2026-11-02",
    ends_at: "2027-01-01",
    days_left,
    exposure_id,
  };
}

describe("formatViews", () => {
  it("formats compactly", () => {
    expect(formatViews(950000)).toBe("950K");
    expect(formatViews(1_234_000)).toBe("1.2M");
    expect(formatViews(812)).toBe("812");
  });
  it("shows a dash for missing values", () => {
    expect(formatViews(null)).toBe("—");
    expect(formatViews(undefined)).toBe("—");
  });
});

describe("formatEngagement", () => {
  it("formats a ratio as a percentage with one decimal", () => {
    expect(formatEngagement(0.021)).toBe("2.1%");
    expect(formatEngagement(0)).toBe("0.0%");
  });
  it("keeps two significant digits below 1% so small ratios never read as zero", () => {
    expect(formatEngagement(0.0005)).toBe("0.05%");
    expect(formatEngagement(0.0027)).toBe("0.27%");
    expect(formatEngagement(0.00013)).toBe("0.013%");
    expect(formatEngagement(0.0099)).toBe("0.99%");
  });
  it("shows a dash for missing values", () => {
    expect(formatEngagement(null)).toBe("—");
    expect(formatEngagement(undefined)).toBe("—");
  });
});

describe("initials", () => {
  it("takes the first letters of the first two words", () => {
    expect(initials("Anda Ionescu (mock)")).toBe("AI");
    expect(initials("tudor")).toBe("T");
  });
  it("falls back to ? for a blank name", () => {
    expect(initials("  ")).toBe("?");
  });
});

describe("cardBadges", () => {
  it("says No paid posts for a clean ledger", () => {
    expect(cardBadges({ paid_exposures_count: 0, active_cooldowns_count: 0 })).toEqual([
      { tone: "clean", label: "No paid posts" },
    ]);
  });
  it("puts active cooldowns first, then paid posts, in singular", () => {
    expect(cardBadges({ paid_exposures_count: 1, active_cooldowns_count: 1 })).toEqual([
      { tone: "hard", label: "1 active cooldown" },
      { tone: "neutral", label: "1 paid post" },
    ]);
  });
  it("uses plurals", () => {
    const labels = cardBadges({ paid_exposures_count: 3, active_cooldowns_count: 2 }).map(
      (b) => b.label,
    );
    expect(labels).toEqual(["2 active cooldowns", "3 paid posts"]);
  });
  it("shows only paid posts when no cooldown is active", () => {
    expect(cardBadges({ paid_exposures_count: 2, active_cooldowns_count: 0 })).toEqual([
      { tone: "neutral", label: "2 paid posts" },
    ]);
  });
});

describe("exposureBadge", () => {
  it("marks the paid post that holds an active cooldown", () => {
    expect(exposureBadge(exposure({ id: 7 }), [cooldown(7, 23)])).toEqual({
      tone: "hard",
      label: "Paid ad · cooldown, 23 days left",
    });
    expect(exposureBadge(exposure({ id: 7 }), [cooldown(7, 1)]).label).toBe(
      "Paid ad · cooldown, 1 day left",
    );
    expect(exposureBadge(exposure({ id: 7 }), [cooldown(7, 0)]).label).toBe(
      "Paid ad · cooldown ends today",
    );
  });
  it("marks an older paid post as cooldown over", () => {
    expect(exposureBadge(exposure({ id: 5 }), [cooldown(7, 23)])).toEqual({
      tone: "neutral",
      label: "Paid ad · cooldown over",
    });
  });
  it("labels unpaid exposures by type, in yellow", () => {
    expect(exposureBadge(exposure({ id: 1, exposure_type: "organic_visual" }), [])).toEqual({
      tone: "soft",
      label: "Organic visual",
    });
    expect(exposureBadge(exposure({ id: 1, exposure_type: "audio_mention" }), [])).toEqual({
      tone: "soft",
      label: "Audio mention",
    });
    expect(exposureBadge(exposure({ id: 1, exposure_type: "safety_risk" }), [])).toEqual({
      tone: "soft",
      label: "Safety risk",
    });
  });
});

describe("timeline", () => {
  it("orders newest first, ties by id descending, without mutating the input", () => {
    const input = [
      exposure({ id: 1, posted_at: "2026-08-01T00:00:00Z" }),
      exposure({ id: 2, posted_at: "2026-11-20T00:00:00Z" }),
      exposure({ id: 3, posted_at: "2026-08-01T00:00:00Z" }),
    ];
    expect(timeline(input).map((e) => e.id)).toEqual([2, 3, 1]);
    expect(input.map((e) => e.id)).toEqual([1, 2, 3]);
  });
});

describe("parseCreatorId", () => {
  it("accepts positive integers only", () => {
    expect(parseCreatorId("12")).toBe(12);
    for (const raw of ["0", "-1", "1.5", "abc", "", "12abc"]) {
      expect(parseCreatorId(raw)).toBeNull();
    }
  });
});

describe("loadErrorMessage", () => {
  it("explains each failure in plain words", () => {
    expect(loadErrorMessage(new BackendUnreachableError(new TypeError("x")))).toBe(
      "Can't reach the backend. Start it with pnpm dev, then retry.",
    );
    expect(loadErrorMessage(new ApiError(400, { detail: "X-Org-Id header is required" }))).toBe(
      "No organization selected.",
    );
    expect(loadErrorMessage(new ApiError(404, { detail: "Unknown organization: 24" }))).toBe(
      "This organization no longer exists. Pick one in the top bar.",
    );
    expect(loadErrorMessage(new ApiError(500, {}))).toBe(
      "The backend answered with an error (500).",
    );
    expect(loadErrorMessage(new Error("x"))).toBe("Something went wrong loading this page.");
  });
});
