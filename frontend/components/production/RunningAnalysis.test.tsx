import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis } from "@/lib/production";

const get = vi.fn();
const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { GET: (...args: unknown[]) => get(...args), POST: (...args: unknown[]) => post(...args) },
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
const refreshRuns = vi.fn(async () => {});
vi.mock("@/lib/production-runs", () => ({ useProductionRuns: () => ({ refresh: refreshRuns }) }));

import { RunningAnalysis, RunStatusLine } from "./RunningAnalysis";

type Production = ProductionAnalysis["production"];
type Run = Production["run"];
const fixture = raw as ProductionAnalysis;
const ok = (data: unknown, status = 200) => Promise.resolve({ data, response: new Response(null, { status }) });

const RUNNING: Run = {
  ...fixture.production.run,
  status: "analyzing",
  error: null,
  events: [
    { step: "split_scenes", status: "done", detail: "7 scenes" },
    { step: "detect_opportunities", status: "running", detail: "Batch 1 of 2" },
  ],
};

function analysisWith(run: Run): ProductionAnalysis {
  return { ...fixture, production: { ...fixture.production, run } };
}

async function tick(ms = 2000) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("RunningAnalysis", () => {
  it("shows the started steps, then the waiting ones, by the spec's labels", () => {
    render(<RunningAnalysis production={{ ...fixture.production, run: RUNNING }} />);
    expect(screen.getByRole("heading", { name: "Weekend la mare" })).toBeInTheDocument();
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(8);
    expect(items[0]).toHaveTextContent("Splitting the script into scenes");
    expect(items[1]).toHaveTextContent("Finding sponsor moments");
    expect(items[2]).toHaveTextContent("Pricing the slotsWaiting");
  });

  it("polls every 2 s and re-reads the page once the run is ready", async () => {
    get.mockImplementationOnce(() => ok(analysisWith(RUNNING))).mockImplementation(() =>
      ok(analysisWith({ ...RUNNING, status: "ready" })),
    );
    render(<RunningAnalysis production={{ ...fixture.production, run: RUNNING }} />);
    await tick(1999);
    expect(get).not.toHaveBeenCalled();
    await tick(1);
    expect(get).toHaveBeenCalledWith("/api/productions/{production_id}", {
      params: { path: { production_id: fixture.production.id } },
    });
    expect(refresh).not.toHaveBeenCalled();
    await tick();
    expect(refresh).toHaveBeenCalledOnce();
    expect(refreshRuns).toHaveBeenCalledOnce();
    await tick(10_000);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it("shows a failed run with Run again, which starts it and polls again", async () => {
    const failed: Run = {
      ...RUNNING,
      status: "failed",
      error: "Gemini rate limit: try again in a minute",
      events: [{ step: "split_scenes", status: "error", detail: "Gemini rate limit: try again in a minute" }],
    };
    post.mockImplementation(() => ok({ ...RUNNING, events: [] }, 202));
    get.mockImplementation(() => ok(analysisWith(RUNNING)));
    render(<RunningAnalysis production={{ ...fixture.production, run: failed }} />);
    expect(screen.getByText("Gemini rate limit: try again in a minute")).toBeInTheDocument();
    await tick(10_000);
    expect(get).not.toHaveBeenCalled();
    await act(async () => screen.getByRole("button", { name: "Run again" }).click());
    expect(post).toHaveBeenCalledWith("/api/productions/{production_id}/analyze", {
      params: { path: { production_id: fixture.production.id } },
    });
    expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
    await tick();
    expect(get).toHaveBeenCalledOnce();
  });
});

describe("RunStatusLine", () => {
  it("says nothing for a clean ready run", () => {
    const { container } = render(<RunStatusLine productionId={1} run={fixture.production.run} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says the prices and sponsors are updating while a re-run goes", () => {
    render(<RunStatusLine productionId={1} run={RUNNING} />);
    expect(screen.getByRole("status")).toHaveTextContent("Updating prices and sponsors…");
  });

  it("shows the warning of a run that saved with scenes not checked", () => {
    render(
      <RunStatusLine
        productionId={1}
        run={{ ...fixture.production.run, error: "Saved, but the safety check failed for scenes 3" }}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Saved, but the safety check failed for scenes 3");
    expect(screen.getByRole("button", { name: "Run again" })).toBeInTheDocument();
  });
});
