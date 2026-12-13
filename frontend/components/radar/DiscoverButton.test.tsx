import { Activity } from "react";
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

import { DiscoverButton } from "./DiscoverButton";

afterEach(() => vi.clearAllMocks());

const discovery = {
  new_prospects: 3,
  seen_again: 10,
  skipped_known: 2,
  notes: ["youtube_search 'vlog' skipped: search returned 403"],
  prospects: [],
};

describe("DiscoverButton", () => {
  it("runs discovery once, shows the counts and notes, and refreshes the list", async () => {
    post.mockResolvedValue({ data: discovery, response: new Response(null, { status: 200 }) });
    render(<DiscoverButton />);
    await userEvent.click(screen.getByRole("button", { name: "Discover" }));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0]![0]).toBe("/api/radar/future-stars/discover");
    expect(await screen.findByText("3 new, 10 seen again, 2 already tracked")).toBeInTheDocument();
    expect(screen.getByText(discovery.notes[0]!)).toBeInTheDocument();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("shows a progress hint while searching", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<DiscoverButton />);
    await userEvent.click(screen.getByRole("button", { name: "Discover" }));
    expect(screen.getByText(/Searching TikTok, YouTube and Influencers.club, up to 4 minutes/)).toBeInTheDocument();
  });

  it("unlocks the button when hidden mid-run and shown again (Activity)", async () => {
    let signal: AbortSignal | undefined;
    post.mockImplementation((_path: string, init: { signal: AbortSignal }) => {
      signal = init.signal;
      return new Promise(() => {});
    });
    const tree = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <DiscoverButton />
      </Activity>
    );
    const { rerender } = render(tree("visible"));
    await userEvent.click(screen.getByRole("button", { name: "Discover" }));
    expect(screen.getByRole("button", { name: "Searching…" })).toBeDisabled();
    rerender(tree("hidden"));
    expect(signal?.aborted).toBe(true);
    rerender(tree("visible"));
    expect(screen.getByRole("button", { name: "Discover" })).toBeEnabled();
    expect(screen.queryByText(/up to 4 minutes/)).not.toBeInTheDocument();
  });

  it("shows the error and does not refresh", async () => {
    post.mockResolvedValue({
      error: { detail: "boom" },
      response: new Response(null, { status: 500 }),
    });
    render(<DiscoverButton />);
    await userEvent.click(screen.getByRole("button", { name: "Discover" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });
});
