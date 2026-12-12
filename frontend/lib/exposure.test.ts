import { describe, expect, it } from "vitest";
import {
  SEVERITY_META,
  formatPostedAt,
  youtubeEmbedUrl,
  youtubeThumbnailUrl,
  zoomOrigin,
} from "./exposure";
import { MOCK_EXPOSURES } from "./exposure.mocks";

describe("SEVERITY_META", () => {
  it("labels each severity", () => {
    expect(SEVERITY_META.hard_block.label).toBe("Hard Block");
    expect(SEVERITY_META.soft_warning.label).toBe("Soft Warning");
    expect(SEVERITY_META.clean.label).toBe("Clean");
    expect(SEVERITY_META.prior_partner.label).toBe("Prior partner");
  });

  it("maps severities to red, yellow and green tones", () => {
    expect(SEVERITY_META.hard_block.tone).toBe("hard");
    expect(SEVERITY_META.soft_warning.tone).toBe("soft");
    expect(SEVERITY_META.clean.tone).toBe("clean");
    expect(SEVERITY_META.prior_partner.tone).toBe("clean");
  });
});

describe("youtubeEmbedUrl", () => {
  it("starts at whole seconds", () => {
    expect(youtubeEmbedUrl("abc123", 83.7)).toBe(
      "https://www.youtube-nocookie.com/embed/abc123?start=83&autoplay=1",
    );
  });

  it("clamps a negative start to zero", () => {
    expect(youtubeEmbedUrl("abc123", -5)).toBe(
      "https://www.youtube-nocookie.com/embed/abc123?start=0&autoplay=1",
    );
  });
});

describe("youtubeEmbedUrl without a start time", () => {
  it("falls back to 0 for NaN", () => {
    expect(youtubeEmbedUrl("abc123", NaN)).toBe(
      "https://www.youtube-nocookie.com/embed/abc123?start=0&autoplay=1",
    );
  });
});

describe("zoomOrigin", () => {
  const box = { left: 100, top: 50, width: 200, height: 100 };
  it("is relative to the box", () => {
    expect(zoomOrigin(250, 75, box)).toBe("75% 25%");
  });
  it("clamps to 0-100%", () => {
    expect(zoomOrigin(0, 1000, box)).toBe("0% 100%");
  });
  it("centres on a degenerate box", () => {
    expect(zoomOrigin(5, 5, { left: 0, top: 0, width: 0, height: 0 })).toBe("50% 50%");
  });
});

describe("formatPostedAt", () => {
  it("formats an ISO date as day, short month, year", () => {
    expect(formatPostedAt("2026-11-03")).toBe("3 Nov 2026");
  });

  it("returns an unparseable value unchanged", () => {
    expect(formatPostedAt("not a date")).toBe("not a date");
  });
});

describe("MOCK_EXPOSURES", () => {
  it("covers every severity, a video and an image", () => {
    const severities = new Set(MOCK_EXPOSURES.map((e) => e.severity));
    expect(severities).toEqual(
      new Set(["hard_block", "soft_warning", "clean", "prior_partner"]),
    );
    expect(MOCK_EXPOSURES.some((e) => e.media.kind === "youtube")).toBe(true);
    expect(
      MOCK_EXPOSURES.some(
        (e) => e.media.kind === "image" && e.media.src === "/mock/cover.svg",
      ),
    ).toBe(true);
  });
});

describe("youtubeThumbnailUrl", () => {
  it("points at the video's high-quality still", () => {
    expect(youtubeThumbnailUrl("abc123")).toBe(
      "https://i.ytimg.com/vi/abc123/hqdefault.jpg",
    );
  });
});
