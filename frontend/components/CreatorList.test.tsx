import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CreatorSummary } from "@/lib/creators";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { CreatorList } from "./CreatorList";

function creator(id: number, name: string, is_roster: boolean): CreatorSummary {
  return {
    id,
    name,
    is_roster,
    handles: {},
    median_views_10: 100000,
    comments_to_views: 0.01,
    index_status: "ready",
    paid_exposures_count: 0,
    active_cooldowns_count: 0,
    is_premium: false,
    refused_categories: [],
    category_factors: {},
  };
}

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

describe("CreatorList", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
    refresh.mockReset();
  });

  it("lists roster and watchlist creators in two sections, fetched after io()", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok([creator(1, "Anda", true), creator(2, "Tudor", true), creator(3, "Outsider", false)]);
    });
    render(await CreatorList());
    expect(get).toHaveBeenCalledWith("/api/creators");
    expect(order).toEqual(["io", "get"]);
    expect(screen.getByRole("heading", { name: "Roster" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Watchlist" })).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "/creators/1",
      "/creators/2",
      "/creators/3",
    ]);
  });

  it("omits the Watchlist section when there are no watchlist creators", async () => {
    get.mockResolvedValueOnce(ok([creator(1, "Anda", true)]));
    render(await CreatorList());
    expect(screen.queryByRole("heading", { name: "Watchlist" })).toBeNull();
  });

  it("points to Setup when the organization has no creators", async () => {
    get.mockResolvedValueOnce(ok([]));
    render(await CreatorList());
    expect(screen.getByText("No creators yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Setup" })).toHaveAttribute("href", "/setup");
  });

  it("shows an error with Retry, and no creators, when the backend is unreachable", async () => {
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await CreatorList());
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Can't reach the backend. Start it with pnpm dev, then retry.",
    );
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("says No organization selected when the backend asks for one", async () => {
    get.mockResolvedValueOnce({
      error: { detail: "X-Org-Id header is required" },
      response: { ok: false, status: 400 },
    });
    render(await CreatorList());
    expect(screen.getByRole("alert")).toHaveTextContent("No organization selected.");
  });
});
