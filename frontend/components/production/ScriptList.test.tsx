import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../contracts/mocks/productions.json";
import type { ProductionSummary } from "@/lib/script-runs";

const post = vi.fn();
const del = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    POST: (...args: unknown[]) => post(...args),
    DELETE: (...args: unknown[]) => del(...args),
  },
}));
const refresh = vi.fn(async () => {});
let runs: { productions: ProductionSummary[]; loaded: boolean } = { productions: [], loaded: false };
vi.mock("@/lib/production-runs", () => ({ useProductionRuns: () => ({ ...runs, refresh }) }));

import { HELD_REASON, ScriptList } from "./ScriptList";

const rows = fixture as ProductionSummary[];
const [analyzing, ready, failed] = rows as [ProductionSummary, ProductionSummary, ProductionSummary];
const answered = (status: number) => Promise.resolve({ data: {}, response: new Response(null, { status }) });

const row = (title: string) => screen.getByText(title).closest("li") as HTMLElement;

beforeEach(() => {
  runs = { productions: [], loaded: false };
  post.mockReset();
  del.mockReset();
  refresh.mockClear();
});

describe("ScriptList", () => {
  it("shows the server's list until the tracker has read its own", () => {
    const { rerender } = render(<ScriptList initial={[ready]} />);
    expect(screen.getByText("Weekend la mare")).toBeInTheDocument();
    runs = { productions: [failed], loaded: true };
    rerender(<ScriptList initial={[ready]} />);
    expect(screen.queryByText("Weekend la mare")).toBeNull();
    expect(screen.getByText("Drumul spre festival")).toBeInTheDocument();
  });

  it("says there are no scripts yet", () => {
    render(<ScriptList initial={[]} />);
    expect(screen.getByText("No scripts yet. Drop one above.")).toBeInTheDocument();
  });

  it("shows an analyzing row with its step, n of 8", () => {
    render(<ScriptList initial={rows} />);
    const r = row("100 de lei, 24 de ore");
    expect(within(r).getByRole("img", { name: "Analyzing" })).toBeInTheDocument();
    expect(within(r).getByText("Finding sponsor moments")).toBeInTheDocument();
    expect(within(r).getByText("step 2 of 8")).toBeInTheDocument();
    expect(within(r).queryByRole("link")).toBeNull();
    expect(within(r).queryByRole("button", { name: "More" })).toBeNull();
  });

  it("shows a ready row that opens the results", () => {
    render(<ScriptList initial={rows} />);
    const r = row("Weekend la mare");
    expect(within(r).getByRole("img", { name: "Ready" })).toBeInTheDocument();
    expect(within(r).getByRole("link", { name: "Weekend la mare" })).toHaveAttribute("href", "/script-to-sponsors/1");
    expect(within(r).getByText("Film, 6 slots to review, €120,000")).toBeInTheDocument();
  });

  it("shows a failed row with the reason, and Retry starts the analysis again", async () => {
    post.mockImplementation(() => answered(202));
    render(<ScriptList initial={rows} />);
    const r = row("Drumul spre festival");
    expect(
      within(r).getByText('Stopped at "Finding sponsor moments": Gemini rate limit: try again in a minute'),
    ).toBeInTheDocument();
    await userEvent.click(within(r).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(post).toHaveBeenCalledWith("/api/productions/{production_id}/analyze", {
      params: { path: { production_id: failed.id } },
    });
  });

  it("asks before removing, then deletes and reads the list again", async () => {
    del.mockImplementation(() => answered(204));
    render(<ScriptList initial={rows} />);
    await userEvent.click(within(row("Weekend la mare")).getByRole("button", { name: "More" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Remove" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Remove Weekend la mare?");
    expect(dialog).toHaveTextContent("Its slots are deleted too.");
    expect(del).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(del).toHaveBeenCalledWith("/api/productions/{production_id}", {
      params: { path: { production_id: ready.id } },
    });
  });

  it("disables Remove, with the reason, for a script with a held slot", async () => {
    render(<ScriptList initial={[{ ...ready, removable: false }]} />);
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    const item = await screen.findByRole("menuitem", { name: new RegExp(`^Remove`) });
    expect(item).toHaveAttribute("aria-disabled", "true");
    expect(item).toHaveTextContent(HELD_REASON);
  });
});
