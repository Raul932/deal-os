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

import { FAILURES_BEFORE_NOTICE, POLL_INTERVAL_MS, useCreatorPolling } from "./use-creator-polling";

function row(id: number, index_status: CreatorSummary["index_status"]): CreatorSummary {
  return { id, name: `C${id}`, is_roster: true, handles: {}, index_status, paid_exposures_count: 0, active_cooldowns_count: 0 };
}
const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });

function setup(initial: CreatorSummary[], onSettled = vi.fn()) {
  return renderHook(() => {
    const [rows, setRows] = useState(initial);
    const { unreachable } = useCreatorPolling(rows, setRows, { onSettled });
    return { rows, unreachable };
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
    await tick();
    await tick();
    expect(result.current.unreachable).toBe(false);
    await tick();
    expect(result.current.unreachable).toBe(true);
    expect(result.current.rows[0].index_status).toBe("indexing");
    get.mockImplementation(() => ok([row(1, "ready")]));
    await tick();
    expect(result.current.unreachable).toBe(false);
    expect(result.current.rows[0].index_status).toBe("ready");
  });
});
