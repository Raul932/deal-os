import { describe, expect, it, vi } from "vitest";

import eventsFixture from "../../contracts/mocks/events_analyze_url.json";
import {
  analyzeErrorMessage,
  analyzeUrl,
  canAddSponsor,
  rosterLabel,
  canTurnIntoOpportunity,
  evidenceLabel,
  VERDICT_LABEL,
  type AdBrand,
  type AdEvidence,
  brandRows,
  checkUrl,
  formatSecond,
  incompleteNotes,
  isLinkError,
  transcriptExcerpt,
  videoAt,
  type AnalyzeUrlEvent,
  type AudioMention,
  type TranscriptChunk,
  type UrlAnalysis,
} from "./analyze-url";
import { ApiError, BackendUnreachableError } from "./api";
import { loadErrorMessage } from "./creators";
import { RunError, type RunEvent } from "./sse";

const EVENTS = eventsFixture as AnalyzeUrlEvent[];
const ANALYSIS = EVENTS[EVENTS.length - 1].result as UrlAnalysis;

const URL_MSG = "Paste a link to a video, like https://www.youtube.com/watch?v=…";

function mention(timestamp_sec: number, over: Partial<AudioMention> = {}): AudioMention {
  return { brand: "Pepsi", is_sponsored: false, quote: "q", timestamp_sec, confidence: 0.5, ...over };
}

const CHUNKS: TranscriptChunk[] = Array.from({ length: 20 }, (_, i) => ({
  start_sec: i * 10,
  text: `line ${i}`,
}));

describe("checkUrl", () => {
  it("accepts and trims an https link", () => {
    expect(checkUrl("  https://youtu.be/abc  ")).toEqual({ ok: true, url: "https://youtu.be/abc" });
  });

  it.each(["ftp://x", "", "hello", "   "])("rejects %j", (text) => {
    expect(checkUrl(text)).toEqual({ ok: false, message: URL_MSG });
  });

  it.each([
    ["youtube.com/watch?v=1", "https://youtube.com/watch?v=1"],
    [" www.tiktok.com/@x/video/123 ", "https://www.tiktok.com/@x/video/123"],
    ["http://youtu.be/abc", "http://youtu.be/abc"],
  ])("accepts %j by adding https:// when there is no scheme", (text, url) => {
    expect(checkUrl(text)).toEqual({ ok: true, url });
  });
});

describe("formatSecond", () => {
  it.each([
    [0, "0:00"],
    [42, "0:42"],
    [754, "12:34"],
  ])("%i → %s", (sec, text) => {
    expect(formatSecond(sec)).toBe(text);
  });
});

describe("videoAt", () => {
  it("adds t= to a youtube.com watch link", () => {
    expect(videoAt("https://www.youtube.com/watch?v=abc", 42)).toBe(
      "https://www.youtube.com/watch?v=abc&t=42s",
    );
  });

  it("adds t= to a youtu.be link", () => {
    expect(videoAt("https://youtu.be/abc", 42)).toBe("https://youtu.be/abc?t=42s");
  });

  it("leaves a TikTok link alone", () => {
    const url = "https://www.tiktok.com/@a/video/1";
    expect(videoAt(url, 42)).toBe(url);
  });
});

describe("transcriptExcerpt", () => {
  it("takes the mention's chunk and its neighbours", () => {
    const lines = transcriptExcerpt(CHUNKS, [mention(95)]);
    expect(lines.map((l) => [l.start_sec, l.mention])).toEqual([
      [80, false],
      [90, true],
      [100, false],
    ]);
  });

  it("falls back to the first 6 chunks without mentions", () => {
    const lines = transcriptExcerpt(CHUNKS, []);
    expect(lines.map((l) => l.start_sec)).toEqual([0, 10, 20, 30, 40, 50]);
    expect(lines.every((l) => !l.mention)).toBe(true);
  });

  it("caps at 8 lines in time order with no duplicates", () => {
    const lines = transcriptExcerpt(CHUNKS, [mention(150), mention(15), mention(55), mention(105)]);
    const secs = lines.map((l) => l.start_sec);
    expect(secs.length).toBeLessThanOrEqual(8);
    expect(secs).toEqual([...secs].sort((a, b) => a - b));
    expect(new Set(secs).size).toBe(secs.length);
  });

  it("keeps every mention's own line when there are more than fit", () => {
    const lines = transcriptExcerpt(CHUNKS, [mention(15), mention(55), mention(105), mention(150)]);
    expect(lines.length).toBeLessThanOrEqual(8);
    expect(lines.filter((l) => l.mention).map((l) => l.start_sec)).toEqual([10, 50, 100, 150]);
  });

  it("returns nothing for an empty transcript", () => {
    expect(transcriptExcerpt([], [mention(5)])).toEqual([]);
  });
});

describe("brandRows", () => {
  it("merges the fixture's Red Bull sources into one row", () => {
    const rows = brandRows(ANALYSIS);
    expect(rows).toHaveLength(1);
    const [row] = rows;
    expect(row.brand).toBe("Red Bull");
    expect(row.sponsored).toBe(true);
    expect(row.mentions).toHaveLength(1);
    expect(row.detections).toHaveLength(1);
    expect(row.exposure?.id).toBe(2);
    expect(row.confidence).toBe(0.93);
    expect(row.textDetections).toHaveLength(1);
  });

  it("includes a paid-in-the-text brand with no audio or visual hit", () => {
    const rows = brandRows({
      ...ANALYSIS,
      audio_mentions: [],
      visual_detections: [],
      exposures: [],
      text_detections: [{ brand: "NordVPN", category: "vpn", matched_text: "#ad NordVPN", confidence: 0.8 }],
    });
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ brand: "NordVPN", sponsored: true, confidence: 0.8 });
    expect(rows[0].textDetections[0].matched_text).toBe("#ad NordVPN");
  });

  it("shows an exposure-only brand with its real confidence", () => {
    const rows = brandRows({
      ...ANALYSIS,
      audio_mentions: [],
      visual_detections: [],
      text_detections: [],
      exposures: [{ ...ANALYSIS.exposures[0], brand: "Nike", confidence: 0.9 }],
    });
    expect(rows[0].confidence).toBe(0.9);
  });

  it("joins brands spelled differently by the two layers", () => {
    const rows = brandRows({
      ...ANALYSIS,
      visual_detections: [{ ...ANALYSIS.visual_detections[0], brand: "RED BULL" }],
    });
    expect(rows).toHaveLength(1);
    expect(rows[0].brand).toBe("Red Bull");
    expect(rows[0].detections).toHaveLength(1);
  });

  it("sorts sponsored brands first, then by confidence", () => {
    const rows = brandRows({
      ...ANALYSIS,
      audio_mentions: [
        mention(1, { brand: "Fanta", confidence: 0.99 }),
        mention(2, { brand: "Pepsi", is_sponsored: true, confidence: 0.6 }),
      ],
      visual_detections: [],
      text_detections: [],
      exposures: [],
    });
    expect(rows.map((r) => r.brand)).toEqual(["Pepsi", "Fanta"]);
  });

  it("uses the most confident exposure of a brand", () => {
    const base = ANALYSIS.exposures[0];
    const rows = brandRows({
      ...ANALYSIS,
      exposures: [
        { ...base, id: 10, confidence: 0.5 },
        { ...base, id: 11, confidence: 0.9 },
      ],
    });
    expect(rows[0].exposure?.id).toBe(11);
  });
});

describe("analyzeUrl", () => {
  const sse = (events: unknown[]) =>
    vi.fn(
      async () =>
        new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""), {
          headers: { "Content-Type": "text/event-stream" },
        }),
    );

  it("streams the events and resolves with the result", async () => {
    const seen: RunEvent[] = [];
    const result = await analyzeUrl("https://youtu.be/abc", {
      fetch: sse(EVENTS),
      onEvent: (e) => seen.push(e),
    });
    expect(result).toEqual(ANALYSIS);
    expect(seen).toHaveLength(EVENTS.length);
  });

  it("fails when the final event carries no result", async () => {
    const last = { step: "save_analysis", status: "done", detail: "", result_id: 1, result: null };
    const run = analyzeUrl("https://youtu.be/abc", { fetch: sse([last]) });
    await expect(run).rejects.toBeInstanceOf(RunError);
    await expect(analyzeUrl("https://youtu.be/abc", { fetch: sse([last]) })).rejects.toThrow(
      "The analysis finished without a result.",
    );
  });
});

describe("analyzeErrorMessage", () => {
  it("shows the backend's detail", () => {
    const detail = "Only YouTube and TikTok links are supported.";
    expect(analyzeErrorMessage(new ApiError(422, { detail }))).toBe(detail);
  });

  it("falls back for a non-string detail", () => {
    const error = new ApiError(422, { detail: [{ msg: "x" }] });
    expect(analyzeErrorMessage(error)).toBe(loadErrorMessage(error));
  });

  it("explains an unreachable backend", () => {
    expect(analyzeErrorMessage(new BackendUnreachableError(new TypeError("x")))).toBe(
      "Can't reach the backend. Start it with pnpm dev, then retry.",
    );
  });

  it("explains a busy organization on a 429, without a link error", () => {
    const error = new ApiError(429, { detail: "An analysis is already running for this organization." });
    expect(analyzeErrorMessage(error)).toMatch(/already running/);
    expect(isLinkError(error)).toBe(false);
    expect(isLinkError(new ApiError(422, { detail: "x" }))).toBe(true);
  });

  it("keeps the unknown-organization guidance over the raw detail", () => {
    const error = new ApiError(404, { detail: "Unknown organization 5" });
    expect(analyzeErrorMessage(error)).toBe(loadErrorMessage(error));
    expect(analyzeErrorMessage(error)).toMatch(/no longer exists/);
  });

  it("passes a run error through", () => {
    expect(analyzeErrorMessage(new RunError("boom"))).toBe("boom");
  });
});

describe("incompleteNotes", () => {
  const step = (detail: string): RunEvent => ({ step: "s", status: "done", detail });

  it("collects the notes of failed or skipped checks", () => {
    expect(
      incompleteNotes([
        step("Audio check failed: quota"),
        step("Found 2 brands"),
        step("No contact sheet: the video URL is not a TikTok host"),
        step("Visual check failed: x"),
        step("No visual check: no contact sheet"),
      ]),
    ).toHaveLength(4);
  });

  it("is empty for the fixture's clean run", () => {
    expect(incompleteNotes(EVENTS)).toEqual([]);
  });
});

describe("ad check helpers", () => {
  const speech: AdEvidence = { source: "speech", quote: "folosiți codul X10", timestamp_sec: 252 };
  const brandX: AdBrand = { brand: "Brand X", in_catalog: false, is_roster: false, kind: "promotional", evidence: [speech] };

  it("labels the three verdicts", () => {
    expect(VERDICT_LABEL).toEqual({ ad: "Ad", likely_ad: "Likely ad", not_ad: "Not an ad" });
  });

  it("labels each evidence source", () => {
    expect(evidenceLabel({ source: "paid_flag", quote: "Platform paid label" })).toBe("Paid label");
    expect(evidenceLabel({ source: "title", quote: "q" })).toBe("Title");
    expect(evidenceLabel({ source: "description", quote: "q" })).toBe("Description");
    expect(evidenceLabel(speech)).toBe("Speech 4:12");
    expect(evidenceLabel({ source: "screen", quote: "Lidl", tile_index: 4 })).toBe("Screen, tile 5");
  });

  it("offers to add a sponsor for any brand that is not a roster sponsor, on a roster post", () => {
    expect(canAddSponsor({ ...ANALYSIS, on_roster: true }, brandX)).toBe(true);
    expect(canAddSponsor({ ...ANALYSIS, on_roster: false }, brandX)).toBe(false);
    const market = { ...brandX, in_catalog: true };
    expect(canAddSponsor({ ...ANALYSIS, on_roster: true }, market)).toBe(true);
    expect(rosterLabel(market)).toBe("market brand, not a roster sponsor");
    const roster = { ...market, is_roster: true };
    expect(canAddSponsor({ ...ANALYSIS, on_roster: true }, roster)).toBe(false);
    expect(rosterLabel(roster)).toBe("roster sponsor");
    expect(rosterLabel(brandX)).toBe("not in catalog");
  });

  it("counts a failed ad check as an incomplete check", () => {
    const step: RunEvent = { step: "detect_ad", status: "done", detail: "Ad check failed: no answer in 7 s" };
    expect(incompleteNotes([step])).toEqual(["Ad check failed: no answer in 7 s"]);
  });

  it("offers opportunities only for a non-roster post the ad check calls an ad", () => {
    const ad = ANALYSIS.ad!;
    expect(canTurnIntoOpportunity({ ...ANALYSIS, on_roster: false, ad: { ...ad, verdict: "ad" } })).toBe(true);
    expect(canTurnIntoOpportunity({ ...ANALYSIS, on_roster: false, ad: { ...ad, verdict: "likely_ad" } })).toBe(true);
    expect(canTurnIntoOpportunity({ ...ANALYSIS, on_roster: true, ad: { ...ad, verdict: "ad" } })).toBe(false);
    expect(canTurnIntoOpportunity({ ...ANALYSIS, on_roster: false, ad: { ...ad, verdict: "not_ad" } })).toBe(false);
    expect(canTurnIntoOpportunity({ ...ANALYSIS, on_roster: false, ad: null })).toBe(false);
  });
});
