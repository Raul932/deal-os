import { describe, expect, it } from "vitest";

import fixture from "../../contracts/mocks/proof_report.json";
import { ApiError, BackendUnreachableError } from "./api";
import {
  clock,
  messageLine,
  proofErrorMessage,
  proofFor,
  sentimentLine,
  trackingLine,
  type ProofReport,
} from "./results";

const report = fixture as ProofReport;

describe("proofFor", () => {
  it("finds the creator's report, or null before the first check", () => {
    const other = { ...report, creator_id: 99 };
    expect(proofFor({ proofs: [other, report] }, report.creator_id)).toBe(report);
    expect(proofFor({ proofs: [other] }, report.creator_id)).toBeNull();
    expect(proofFor({ proofs: [] }, 1)).toBeNull();
  });
});

describe("trackingLine", () => {
  it.each([
    [true, true, "Link found · code found"],
    [true, false, "Link found"],
    [false, true, "Code found"],
    [false, false, "Neither found"],
  ] as const)("link %s, code %s → %s", (link_found, code_found, line) => {
    expect(trackingLine({ link_found, code_found })).toBe(line);
  });
});

describe("messages and comments", () => {
  it("says where a message was found", () => {
    expect(clock(23)).toBe("0:23");
    expect(clock(62.7)).toBe("1:02");
    expect(clock(3725)).toBe("1:02:05");
    expect(messageLine({ found: true, timestamp_sec: 23 })).toBe("Message found at 0:23");
    expect(messageLine({ found: true, timestamp_sec: null })).toBe("Message found in the description");
    expect(messageLine({ found: false, timestamp_sec: null })).toBe("Message not found");
  });

  it("puts the comment split in percent", () => {
    expect(sentimentLine({ comments: 40, positive: 0.6, neutral: 0.3, negative: 0.1 })).toBe(
      "60% positive · 30% neutral · 10% negative",
    );
    expect(sentimentLine({ comments: 0, positive: 0, neutral: 0, negative: 0 })).toBe("No comments");
  });
});

describe("proofErrorMessage", () => {
  it("409 asks for Won first", () => {
    expect(proofErrorMessage(new ApiError(409, { detail: "anything" }))).toBe("Set the deal to Won first");
  });

  it("422 and 503 read as the backend's detail", () => {
    expect(proofErrorMessage(new ApiError(422, { detail: "This post is not a YouTube or TikTok video" }))).toBe(
      "This post is not a YouTube or TikTok video",
    );
    expect(proofErrorMessage(new ApiError(503, { detail: "YOUTUBE_API_KEY is not set" }))).toBe(
      "YOUTUBE_API_KEY is not set",
    );
    expect(proofErrorMessage(new ApiError(422, { detail: [{ msg: "bad" }] }))).toBe(
      "Paste a YouTube or TikTok video link",
    );
  });

  it("502 asks to try again", () => {
    expect(proofErrorMessage(new ApiError(502, { detail: "quota" }))).toBe("The platform did not answer. Try again.");
  });

  it("anything else reads as a load error", () => {
    expect(proofErrorMessage(new BackendUnreachableError(new TypeError("fetch")))).toMatch(/Can't reach the backend/);
    expect(proofErrorMessage(new ApiError(500, null))).toBe("The backend answered with an error (500).");
  });
});
