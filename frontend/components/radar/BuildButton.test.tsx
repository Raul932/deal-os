import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import events from "../../../contracts/mocks/events_radar_build.json";
import type { RunEvent, StreamRunOptions } from "@/lib/sse";

const streamRun = vi.fn();
const push = vi.fn();
vi.mock("@/lib/sse", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/sse")>()),
  streamRun: (...args: unknown[]) => streamRun(...args),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

import { RunError } from "@/lib/sse";
import { BuildButton } from "./BuildButton";
import { BuildLockProvider } from "./BuildLock";

afterEach(() => vi.clearAllMocks());

type Options = StreamRunOptions<"/api/radar/opportunities/{opportunity_id}/build">;
const [first, second] = events as RunEvent[];
const button = () => screen.getByRole("button", { name: /counter-campaign for Glovo/ });

describe("BuildButton", () => {
  it("streams the steps and opens the new offer", async () => {
    streamRun.mockImplementation(async (_path: string, options: Options) => {
      options.onEvent?.(first!);
      options.onEvent?.(second!);
      return 7;
    });
    render(<BuildButton opportunityId={3} brand="Glovo" />);
    expect(button()).toHaveAccessibleName("Build counter-campaign for Glovo");
    await userEvent.click(button());
    const [path, options] = streamRun.mock.calls[0] as [string, Options];
    expect(path).toBe("/api/radar/opportunities/{opportunity_id}/build");
    expect(options.params).toEqual({ path: { opportunity_id: 3 } });
    expect(await screen.findByText(/^Done/)).toBeInTheDocument();
    expect(push).toHaveBeenCalledWith("/offers/7");
  });

  it("ignores a double click", async () => {
    streamRun.mockReturnValue(new Promise(() => {}));
    render(<BuildButton opportunityId={3} brand="Glovo" />);
    await userEvent.dblClick(button());
    expect(streamRun).toHaveBeenCalledTimes(1);
    expect(button()).toBeDisabled();
  });

  it("a failed run marks the running step as error and does not navigate", async () => {
    streamRun.mockImplementation(async (_path: string, options: Options) => {
      options.onEvent?.(first!);
      throw new RunError("Inbound graph failed.");
    });
    render(<BuildButton opportunityId={3} brand="Glovo" />);
    await userEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent("Inbound graph failed.");
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
    expect(button()).toBeEnabled();
  });

  it("unmounting aborts the run silently", async () => {
    let signal: AbortSignal | undefined;
    streamRun.mockImplementation((_path: string, options: Options) => {
      signal = options.signal;
      return new Promise(() => {});
    });
    const { unmount } = render(<BuildButton opportunityId={3} brand="Glovo" />);
    await userEvent.click(button());
    unmount();
    expect(signal?.aborted).toBe(true);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("disables the other cards' Build buttons while one build runs", async () => {
    streamRun.mockReturnValue(new Promise(() => {}));
    render(
      <BuildLockProvider>
        <BuildButton opportunityId={3} brand="Glovo" />
        <BuildButton opportunityId={4} brand="Tazz" />
      </BuildLockProvider>,
    );
    await userEvent.click(button());
    expect(screen.getByRole("button", { name: /counter-campaign for Tazz/ })).toBeDisabled();
    expect(streamRun).toHaveBeenCalledTimes(1);
  });

  it("frees the other cards when a build fails", async () => {
    streamRun.mockRejectedValue(new RunError("Inbound graph failed."));
    render(
      <BuildLockProvider>
        <BuildButton opportunityId={3} brand="Glovo" />
        <BuildButton opportunityId={4} brand="Tazz" />
      </BuildLockProvider>,
    );
    await userEvent.click(button());
    await screen.findByRole("alert");
    expect(screen.getByRole("button", { name: /counter-campaign for Tazz/ })).toBeEnabled();
  });
});
