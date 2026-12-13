import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { ProfileCheckStrip } from "./ProfileCheckStrip";

afterEach(() => vi.clearAllMocks());

const ok = (data: unknown) => ({ data, response: new Response(null, { status: 200 }) });

const queue = (n: number) => ({
  prepared_at: "2026-12-13T09:00:00Z",
  path: "imports/chrome/prospect_checks/queue.json",
  prospects: Array.from({ length: n }, (_, i) => ({
    prospect_id: i + 1,
    platform: "tiktok",
    handle: `ana${i}`,
    profile_url: `https://www.tiktok.com/@ana${i}`,
    followers_stored: 1000,
  })),
});

describe("ProfileCheckStrip", () => {
  it("shows how many prospects are checked", () => {
    render(<ProfileCheckStrip checked={3} total={12} />);
    expect(screen.getByText("Profile check: 3 of 12 checked")).toBeInTheDocument();
  });

  it("prepares the next 10 and says how many went into the queue", async () => {
    post.mockResolvedValue(ok(queue(10)));
    render(<ProfileCheckStrip checked={3} total={12} />);
    await userEvent.click(screen.getByRole("button", { name: "Prepare next 10" }));
    expect(post.mock.calls[0]![0]).toBe("/api/radar/future-stars/checks/queue");
    const status = await screen.findByText("10 prospects written to the queue");
    expect(status.closest("[aria-live]")).not.toBeNull();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("says so when no unchecked prospect is left", async () => {
    post.mockResolvedValue(ok(queue(0)));
    render(<ProfileCheckStrip checked={12} total={12} />);
    await userEvent.click(screen.getByRole("button", { name: "Prepare next 10" }));
    expect(await screen.findByText("No unchecked prospects left")).toBeInTheDocument();
  });

  it("loads the check results and lists the warnings", async () => {
    post.mockResolvedValue(ok({ loaded: 8, skipped: 1, warnings: ["x.json: unknown prospect 99"] }));
    render(<ProfileCheckStrip checked={3} total={12} />);
    await userEvent.click(screen.getByRole("button", { name: "Load check results" }));
    expect(post.mock.calls[0]![0]).toBe("/api/radar/future-stars/checks/import");
    expect(await screen.findByText("8 loaded, 1 skipped")).toBeInTheDocument();
    const warnings = screen.getByRole("list", { name: "Skipped check files" });
    expect(within(warnings).getByText("x.json: unknown prospect 99")).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends one request on a double click", () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<ProfileCheckStrip checked={3} total={12} />);
    const button = screen.getByRole("button", { name: "Load check results" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("shows an API error as an alert and does not refresh", async () => {
    post.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    render(<ProfileCheckStrip checked={3} total={12} />);
    await userEvent.click(screen.getByRole("button", { name: "Prepare next 10" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });
});
