import { describe, expect, it } from "vitest";

import {
  FORMAT_LABEL,
  mainFormat,
  packageLine,
  packageLines,
  packageWhy,
  runPackage,
  samePackage,
  withQuantity,
  type PackageCreator,
} from "./deliverables";

const YOUTUBE: PackageCreator = {
  formats: [
    { format: "youtube_integration", share: 1, max_quantity: 10 },
    { format: "youtube_dedicated", share: 2, max_quantity: 10 },
    { format: "youtube_short", share: 0.25, max_quantity: 10 },
  ],
  deliverables: [{ format: "youtube_integration", quantity: 1 }],
};
/** A creator of an offer saved before deliverables. */
const OLD: PackageCreator = { formats: [], deliverables: [] };

describe("packageLine", () => {
  it("reads the quantities with the format labels", () => {
    expect(
      packageLine([
        { format: "youtube_integration", quantity: 1 },
        { format: "youtube_short", quantity: 1 },
      ]),
    ).toBe("1 × YouTube integration, 1 × YouTube Short");
    expect(packageLine([{ format: "package", quantity: 1 }])).toBe("1 × Standard package");
    expect(packageLine([{ format: "tiktok_video", quantity: 0 }])).toBe("");
  });

  it("labels every format", () => {
    expect(Object.values(FORMAT_LABEL)).toEqual([
      "YouTube integration",
      "Dedicated YouTube video",
      "YouTube Short",
      "TikTok video",
      "Instagram Reel",
      "Instagram Story set",
      "Standard package",
    ]);
  });

  it("gives the build-up's short reason", () => {
    expect(
      packageWhy([
        { format: "youtube_integration", quantity: 1 },
        { format: "youtube_short", quantity: 1 },
      ]),
    ).toBe("1 integration + 1 Short");
  });
});

describe("packages", () => {
  it("the run's package, and none for an old offer", () => {
    expect(runPackage(YOUTUBE)).toEqual({ youtube_integration: 1 });
    expect(runPackage(OLD)).toEqual({});
    expect(mainFormat(YOUTUBE)).toBe("youtube_integration");
    expect(mainFormat(OLD)).toBeNull();
  });

  it("compares packages ignoring formats at 0", () => {
    expect(samePackage({ youtube_integration: 1, youtube_short: 0 }, { youtube_integration: 1 })).toBe(true);
    expect(samePackage({ youtube_integration: 1, youtube_short: 1 }, { youtube_integration: 1 })).toBe(false);
  });

  it("prices lines in the creator's format order; an old offer has one standard package", () => {
    expect(packageLines(YOUTUBE, { youtube_short: 2, youtube_integration: 1 })).toEqual([
      { format: "youtube_integration", quantity: 1, share: 1 },
      { format: "youtube_short", quantity: 2, share: 0.25 },
    ]);
    expect(packageLines(OLD, {})).toEqual([{ format: "package", quantity: 1, share: 1 }]);
  });
});

describe("withQuantity", () => {
  it("clamps to 0–10 and drops formats at 0", () => {
    expect(withQuantity(YOUTUBE, { youtube_integration: 1 }, "youtube_short", 12)).toEqual({
      youtube_integration: 1,
      youtube_short: 10,
    });
    expect(withQuantity(YOUTUBE, { youtube_integration: 1, youtube_short: 1 }, "youtube_short", 0)).toEqual({
      youtube_integration: 1,
    });
  });

  it("clamps to the format's own max_quantity, not a fixed ten", () => {
    const capped: PackageCreator = {
      ...YOUTUBE,
      formats: YOUTUBE.formats?.map((f) => ({ ...f, max_quantity: 3 })),
    };
    expect(withQuantity(capped, { youtube_integration: 1 }, "youtube_short", 10)).toEqual({
      youtube_integration: 1,
      youtube_short: 3,
    });
  });

  it("never empties the package, never adds a format the creator cannot deliver", () => {
    expect(withQuantity(YOUTUBE, { youtube_integration: 1 }, "youtube_integration", 0)).toBeNull();
    expect(withQuantity(YOUTUBE, { youtube_integration: 1 }, "tiktok_video", 1)).toBeNull();
    expect(withQuantity(OLD, {}, "package", 2)).toBeNull();
    expect(withQuantity(YOUTUBE, { youtube_integration: 1 }, "youtube_integration", 1)).toBeNull();
  });
});
