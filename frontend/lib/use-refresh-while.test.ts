import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
const router = { refresh };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

import { useRefreshWhile } from "./use-refresh-while";

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers();
  refresh.mockReset();
  setVisibility("visible");
});
afterEach(() => vi.useRealTimers());

describe("useRefreshWhile", () => {
  it("refreshes after 4 s, then backs off to 8 s, 16 s and 30 s", () => {
    renderHook(() => useRefreshWhile(true, 4000));
    vi.advanceTimersByTime(3999);
    expect(refresh).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(7999);
    expect(refresh).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(16_000);
    expect(refresh).toHaveBeenCalledTimes(3);
    vi.advanceTimersByTime(30_000);
    expect(refresh).toHaveBeenCalledTimes(4);
    vi.advanceTimersByTime(29_999);
    expect(refresh).toHaveBeenCalledTimes(4);
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(5);
  });

  it("stops once it turns inactive, and on unmount", () => {
    const { rerender, unmount } = renderHook(({ active }) => useRefreshWhile(active, 4000), {
      initialProps: { active: true },
    });
    rerender({ active: false });
    vi.advanceTimersByTime(8000);
    expect(refresh).not.toHaveBeenCalled();
    rerender({ active: true });
    unmount();
    vi.advanceTimersByTime(8000);
    expect(refresh).not.toHaveBeenCalled();
  });

  it("never refreshes when inactive", () => {
    renderHook(() => useRefreshWhile(false, 4000));
    vi.advanceTimersByTime(20_000);
    expect(refresh).not.toHaveBeenCalled();
  });

  it("pauses while the tab is hidden, and starts over when it is shown", () => {
    renderHook(() => useRefreshWhile(true, 4000));
    vi.advanceTimersByTime(4000);
    expect(refresh).toHaveBeenCalledTimes(1);
    act(() => setVisibility("hidden"));
    vi.advanceTimersByTime(120_000);
    expect(refresh).toHaveBeenCalledTimes(1);
    act(() => setVisibility("visible"));
    expect(refresh).toHaveBeenCalledTimes(2); // once at once
    vi.advanceTimersByTime(4000); // the wait starts again at 4 s
    expect(refresh).toHaveBeenCalledTimes(3);
  });

  it("gives up after five minutes and says so", () => {
    const { result } = renderHook(() => useRefreshWhile(true, 4000));
    expect(result.current.gaveUp).toBe(false);
    act(() => {
      vi.advanceTimersByTime(5 * 60_000 + 30_000);
    });
    expect(result.current.gaveUp).toBe(true);
    const calls = refresh.mock.calls.length;
    vi.advanceTimersByTime(120_000);
    expect(refresh).toHaveBeenCalledTimes(calls);
  });
});
