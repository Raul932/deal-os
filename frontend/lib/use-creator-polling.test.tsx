import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendUnreachableError } from "./api";
import type { CreatorSummary } from "./setup";

const get = vi.fn();
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  api: { GET: (...args: unknown[]) => get(...args) },
}));

import {
  FAILURES_BEFORE_NOTICE,
  MAX_BACKOFF_MS,
  POLL_INTERVAL_MS,
  STALL_AFTER_MS,
  useCreatorPolling,
} from "./use-creator-polling";

function row(id: number, index_status: CreatorSummary["index_status"]): CreatorSummary {
  return { id, name: `C${id}`, is_roster: true, handles: {}, index_status, paid_exposures_count: 0, active_cooldowns_count: 0, is_premium: false, refused_categories: [], category_factors: {}, platforms: [] };
}
const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });

function setup(initial: CreatorSummary[], onSettled = vi.fn()) {
  return renderHook(() => {
    const [rows, setRows] = useState(initial);
    const polling = useCreatorPolling(rows, setRows, { onSettled });
    return { rows, ...polling };
  });
}

async function tick(ms = POLL_INTERVAL_MS) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("useCreatorPolling", () => {
  it("polls every 2 s while a creator is active and replaces the rows", async () => {
    expect(POLL_INTERVAL_MS).toBe(2000);
    get.mockImplementationOnce(() => ok([row(1, "indexing")])).mockImplementationOnce(() => ok([row(1, "ready")]));
    const { result } = setup([row(1, "pending")]);
    await tick(1999);
    expect(get).not.toHaveBeenCalled();
    await tick(1);
    expect(get).toHaveBeenCalledWith("/api/creators");
    expect(result.current.rows[0].index_status).toBe("indexing");
    await tick();
    expect(result.current.rows[0].index_status).toBe("ready");
  });

  it("stops once nothing is active and calls onSettled once", async () => {
    const onSettled = vi.fn();
    get.mockImplementation(() => ok([row(1, "ready"), row(2, "failed")]));
    setup([row(1, "indexing"), row(2, "ready")], onSettled);
    await tick();
    await tick(10_000);
    expect(get).toHaveBeenCalledOnce();
    expect(onSettled).toHaveBeenCalledOnce();
  });

  it("never polls when nothing is active", async () => {
    setup([row(1, "ready")]);
    await tick(10_000);
    expect(get).not.toHaveBeenCalled();
  });

  it("waits for a slow poll instead of overlapping it", async () => {
    get.mockReturnValue(new Promise(() => {}));
    setup([row(1, "pending")]);
    await tick(8000);
    expect(get).toHaveBeenCalledOnce();
  });

  it("stops on unmount", async () => {
    get.mockImplementation(() => ok([row(1, "pending")]));
    const { unmount } = setup([row(1, "pending")]);
    unmount();
    await tick(10_000);
    expect(get).not.toHaveBeenCalled();
  });

  it("keeps the rows through failures, flags after 3 in a row and recovers", async () => {
    expect(FAILURES_BEFORE_NOTICE).toBe(3);
    get.mockRejectedValue(new BackendUnreachableError(new TypeError("fetch failed")));
    const { result } = setup([row(1, "indexing")]);
    await tick(); // failure 1 at 2 s, next wait 4 s
    await tick(4000); // failure 2, next wait 8 s
    expect(result.current.unreachable).toBe(false);
    await tick(8000); // failure 3
    expect(result.current.unreachable).toBe(true);
    expect(result.current.rows[0].index_status).toBe("indexing");
    get.mockImplementation(() => ok([row(1, "ready")]));
    await tick(16_000);
    expect(result.current.unreachable).toBe(false);
    expect(result.current.rows[0].index_status).toBe("ready");
  });

  it("drops a poll answer when the rows were changed by hand meanwhile", async () => {
    let late: (v: unknown) => void = () => {};
    get.mockReturnValueOnce(new Promise((resolve) => (late = resolve)));
    const { result } = setup([row(1, "pending")]);
    await tick();
    act(() => result.current.markLocalChange());
    await act(async () => late(await ok([row(1, "ready")])));
    expect(result.current.rows[0].index_status).toBe("pending");
  });

  describe("tab visibility, backoff and giving up", () => {
    function setVisibility(state: "hidden" | "visible") {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
      document.dispatchEvent(new Event("visibilitychange"));
    }
    afterEach(() => setVisibility("visible"));

    it("pauses while the tab is hidden and polls at once when it shows again", async () => {
      get.mockImplementation(() => ok([row(1, "indexing")]));
      setup([row(1, "pending")]);
      setVisibility("hidden");
      await tick(60_000);
      expect(get).not.toHaveBeenCalled();
      await act(async () => setVisibility("visible"));
      await tick(0);
      expect(get).toHaveBeenCalledOnce();
    });

    it("backs off after failures, up to 30 s", async () => {
      expect(MAX_BACKOFF_MS).toBe(30_000);
      get.mockRejectedValue(new BackendUnreachableError(new TypeError("fetch failed")));
      setup([row(1, "indexing")]);
      await tick(2000); // call 1; next wait 4 s
      await tick(3999);
      expect(get).toHaveBeenCalledTimes(1);
      await tick(1); // call 2; next wait 8 s
      expect(get).toHaveBeenCalledTimes(2);
      await tick(8000); // call 3; next 16 s
      await tick(16_000); // call 4; next 30 s (capped, not 32 s)
      await tick(30_000);
      expect(get).toHaveBeenCalledTimes(5);
    });

    it("stops after 5 minutes without progress and resumes on request", async () => {
      get.mockImplementation(() => ok([row(1, "indexing")]));
      const { result } = setup([row(1, "pending")]);
      await tick(STALL_AFTER_MS + POLL_INTERVAL_MS);
      expect(result.current.stalled).toBe(true);
      const calls = get.mock.calls.length;
      await tick(60_000);
      expect(get.mock.calls.length).toBe(calls);
      act(() => result.current.resume());
      expect(result.current.stalled).toBe(false);
      await tick();
      expect(get.mock.calls.length).toBe(calls + 1);
    });
  });
});
