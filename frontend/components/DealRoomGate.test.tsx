import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { DealRoomGate } from "./DealRoomGate";

afterEach(() => vi.clearAllMocks());

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const intake = <p>brief intake</p>;

describe("DealRoomGate", () => {
  it("sends an organization with no creators to Setup instead of the intake", async () => {
    get.mockResolvedValue(ok([]));
    render(await DealRoomGate({ children: intake }));
    expect(get).toHaveBeenCalledWith("/api/creators");
    expect(screen.getByText("No creators yet")).toBeInTheDocument();
    expect(screen.getByText("Add your roster in Setup to run a brief against it.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Setup" })).toHaveAttribute("href", "/setup");
    expect(screen.queryByText("brief intake")).toBeNull();
  });

  it("shows the intake once the organization has creators", async () => {
    get.mockResolvedValue(
      ok([{ id: 1, name: "A", is_roster: true, handles: {}, index_status: "pending", paid_exposures_count: 0, active_cooldowns_count: 0 }]),
    );
    render(await DealRoomGate({ children: intake }));
    expect(screen.getByText("brief intake")).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    get.mockResolvedValue({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await DealRoomGate({ children: intake }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("brief intake")).toBeNull();
  });
});
