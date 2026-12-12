import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/productions.json";
import type { ProductionSummary } from "./script-runs";

const get = vi.fn();
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  api: { GET: (...args: unknown[]) => get(...args) },
}));

import { ProductionRunsProvider, useProductionRuns } from "./production-runs";

const [analyzing, ready] = fixture as ProductionSummary[] as [ProductionSummary, ProductionSummary];
const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
const fail = () => Promise.reject(new TypeError("fetch failed"));

function setup() {
  const wrapper = ({ children }: { children: ReactNode }) => <ProductionRunsProvider>{children}</ProductionRunsProvider>;
  return renderHook(() => useProductionRuns(), { wrapper });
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

describe("ProductionRunsProvider", () => {
  it("reads the list once on mount and never polls when nothing analyzes", async () => {
    get.mockImplementation(() => ok([ready]));
    const { result } = setup();
    await tick(0);
    expect(get).toHaveBeenCalledWith("/api/productions");
    expect(result.current.loaded).toBe(true);
    expect(result.current.analyzing).toBe(false);
    await tick(10_000);
    expect(get).toHaveBeenCalledOnce();
  });

  it("polls every 2 s while a script analyzes and stops when it is done", async () => {
    get
      .mockImplementationOnce(() => ok([analyzing, ready]))
      .mockImplementationOnce(() => ok([analyzing, ready]))
      .mockImplementation(() => ok([{ ...analyzing, status: "ready" }, ready]));
    const { result } = setup();
    await tick(0);
    expect(result.current.analyzing).toBe(true);
    await tick(1999);
    expect(get).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(get).toHaveBeenCalledTimes(2);
    await tick();
    expect(get).toHaveBeenCalledTimes(3);
    expect(result.current.analyzing).toBe(false);
    await tick(10_000);
    expect(get).toHaveBeenCalledTimes(3);
  });

  it("makes one notice for a run that finishes, and dismiss removes it", async () => {
    get
      .mockImplementationOnce(() => ok([analyzing]))
      .mockImplementation(() => ok([{ ...analyzing, status: "ready" }]));
    const { result } = setup();
    await tick(0);
    expect(result.current.notices).toEqual([]);
    await tick();
    expect(result.current.notices.map((n) => [n.id, n.status])).toEqual([[analyzing.id, "ready"]]);
    await act(() => result.current.refresh());
    expect(result.current.notices).toHaveLength(1);
    act(() => result.current.dismiss(analyzing.id));
    expect(result.current.notices).toEqual([]);
  });

  it("makes no notice for a run already finished on the first read", async () => {
    get.mockImplementation(() => ok([{ ...analyzing, status: "failed" }, ready]));
    const { result } = setup();
    await tick(0);
    await act(() => result.current.refresh());
    expect(result.current.notices).toEqual([]);
  });

  it("keeps the last list when a read fails, and waits longer after a failure", async () => {
    get.mockImplementationOnce(() => ok([analyzing])).mockImplementation(fail);
    const { result } = setup();
    await tick(0);
    await tick();
    expect(get).toHaveBeenCalledTimes(2);
    expect(result.current.productions.map((p) => p.id)).toEqual([analyzing.id]);
    await tick(2000);
    expect(get).toHaveBeenCalledTimes(2); // the wait doubled to 4 s
    await tick(2000);
    expect(get).toHaveBeenCalledTimes(3);
  });

  it("refresh picks up a run started by an upload", async () => {
    get.mockImplementationOnce(() => ok([ready])).mockImplementation(() => ok([analyzing, ready]));
    const { result } = setup();
    await tick(0);
    expect(result.current.analyzing).toBe(false);
    await act(() => result.current.refresh());
    expect(result.current.analyzing).toBe(true);
  });
});
