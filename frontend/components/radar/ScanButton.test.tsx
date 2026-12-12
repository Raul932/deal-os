import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { scanSummary } from "@/lib/radar";
import { ScanButton } from "./ScanButton";

afterEach(() => vi.clearAllMocks());

const counts = { exposures_scanned: 42, campaigns: 3, opportunities: 7 };
const button = () => screen.getByRole("button", { name: /Scan now|Scanning/ });

describe("ScanButton", () => {
  it("scans, shows the counts and refreshes the feed", async () => {
    post.mockResolvedValue({ data: counts, response: new Response(null, { status: 200 }) });
    render(<ScanButton />);
    await userEvent.click(button());
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0]![0]).toBe("/api/radar/scan");
    expect(await screen.findByText(scanSummary(counts))).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("disables while scanning and ignores a double click", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<ScanButton />);
    await userEvent.dblClick(button());
    expect(post).toHaveBeenCalledTimes(1);
    expect(button()).toBeDisabled();
    expect(button()).toHaveAccessibleName("Scanning…");
  });

  it("shows the backend's detail on 503 and can retry", async () => {
    post.mockResolvedValue({
      error: { detail: "No LLM key configured." },
      response: new Response(null, { status: 503 }),
    });
    render(<ScanButton />);
    await userEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent("No LLM key configured.");
    expect(button()).toBeEnabled();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("unmounting aborts the scan and does not refresh", async () => {
    let signal: AbortSignal | undefined;
    let finish: (v: unknown) => void = () => {};
    post.mockImplementation((_path: string, init?: { signal?: AbortSignal }) => {
      signal = init?.signal;
      return new Promise((resolve) => {
        finish = resolve;
      });
    });
    const { unmount } = render(<ScanButton />);
    await userEvent.click(button());
    unmount();
    expect(signal?.aborted).toBe(true);
    finish({ data: counts, response: new Response(null, { status: 200 }) });
    await new Promise((r) => setTimeout(r, 0));
    expect(refresh).not.toHaveBeenCalled();
  });
});
