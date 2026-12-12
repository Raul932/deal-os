import { describe, expect, it } from "vitest";
import fixture from "../../contracts/mocks/productions.json";
import { finished, rowText, STEP_LABEL, stepText, timeAgo, type ProductionSummary } from "./script-runs";

const rows = fixture as ProductionSummary[];
const [analyzing, ready, failed] = rows as [ProductionSummary, ProductionSummary, ProductionSummary];

describe("rowText", () => {
  it("names the type, the slots to review and their value for a ready script", () => {
    expect(rowText(ready)).toBe("Film, 6 slots to review, €120,000");
  });

  it("drops 'to review' when no slot is a draft", () => {
    expect(rowText({ ...ready, draft_slots: 0 })).toBe("Film, 6 slots, €120,000");
  });

  it("says how many of the slots are left to review", () => {
    expect(rowText({ ...ready, draft_slots: 2 })).toBe("Film, 6 slots, 2 to review, €120,000");
  });

  it("gives the running step of an analyzing script", () => {
    expect(rowText({ ...analyzing, step: "split_scenes" })).toBe("Splitting the script into scenes");
    expect(rowText(analyzing)).toBe("Finding sponsor moments");
  });

  it("gives the failed step and the reason", () => {
    expect(rowText(failed)).toBe('Stopped at "Finding sponsor moments": Gemini rate limit: try again in a minute');
  });

  it("names no type while the type is still pending", () => {
    expect(rowText({ ...ready, type_source: "pending" })).toBe("6 slots to review, €120,000");
  });
});

describe("stepText", () => {
  it("has the eight labels of the spec", () => {
    expect(Object.keys(STEP_LABEL)).toHaveLength(8);
    expect(stepText("generate_rewrites")).toBe("Writing Before / After lines");
  });

  it("falls back to the step name as words", () => {
    expect(stepText("new_step")).toBe("New step");
  });
});

describe("finished", () => {
  it("returns only the runs that were analyzing and are no longer", () => {
    const before = [analyzing, { ...ready, status: "analyzing" as const }, failed];
    const after = [{ ...analyzing, status: "ready" as const }, { ...ready, status: "analyzing" as const }, failed];
    expect(finished(before, after).map((p) => p.id)).toEqual([analyzing.id]);
  });

  it("finds nothing on a list that was never analyzing", () => {
    expect(finished([ready, failed], [ready, failed])).toEqual([]);
  });
});

describe("timeAgo", () => {
  const now = Date.parse("2026-12-12T12:00:00Z");
  it("says how long ago, in words", () => {
    expect(timeAgo("2026-12-12T11:59:30Z", now)).toBe("just now");
    expect(timeAgo("2026-12-12T11:55:00Z", now)).toBe("5 min ago");
    expect(timeAgo("2026-12-12T09:00:00Z", now)).toBe("3 h ago");
    expect(timeAgo("2026-12-11T09:00:00Z", now)).toBe("1 day ago");
    expect(timeAgo("2026-12-09T09:00:00Z", now)).toBe("3 days ago");
  });
});
