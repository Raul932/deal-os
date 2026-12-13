import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { useRefreshWhile } from "./use-refresh-while";

beforeEach(() => {
  vi.useFakeTimers();
  refresh.mockReset();
});
afterEach(() => vi.useRealTimers());

describe("useRefreshWhile", () => {
  it("refreshes every interval while active", () => {
    renderHook(() => useRefreshWhile(true, 4000));
    vi.advanceTimersByTime(3999);
    expect(refresh).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(4000);
    expect(refresh).toHaveBeenCalledTimes(2);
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
});
