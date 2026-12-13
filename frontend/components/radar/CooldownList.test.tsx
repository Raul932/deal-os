import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import cooldowns from "../../../contracts/mocks/cooldowns.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { CooldownList, NO_COOLDOWNS } from "./CooldownList";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = { error: { detail: "boom" }, response: { ok: false, status: 500 } };

async function renderList(answer: unknown) {
  get.mockResolvedValue(answer);
  render(await CooldownList());
}

describe("CooldownList (#37)", () => {
  beforeEach(() => get.mockReset());

  it("lists the cooldowns in the API's order, each creator linking to their profile", async () => {
    // Reversed on purpose: the list keeps whatever order the backend sends.
    const rows = [...cooldowns].reverse();
    await renderList(ok(rows));
    expect(get).toHaveBeenCalledWith("/api/radar/cooldowns");
    const table = screen.getByRole("table", { name: "Cooldowns ending in the next 30 days" });
    const body = within(table).getAllByRole("row").slice(1);
    expect(body).toHaveLength(rows.length);
    rows.forEach((c, i) => {
      const row = within(body[i]!);
      expect(row.getByRole("link", { name: c.creator_name })).toHaveAttribute("href", `/creators/${c.creator_id}`);
      expect(row.getByText(c.brand)).toBeInTheDocument();
    });
    const first = within(body[0]!);
    expect(first.getByText("Ends 19 Jan 2027")).toBeInTheDocument();
    expect(first.getByText(/in 38 days/)).toBeInTheDocument();
    expect(first.getByText("Energy drinks")).toBeInTheDocument();
  });

  it("says today for a cooldown that ends today", async () => {
    await renderList(ok([{ ...cooldowns[0]!, ends_at: "2026-12-13", days_left: 0 }]));
    expect(screen.getByText("Ends 13 Dec 2026")).toBeInTheDocument();
    expect(screen.getByText(/today/)).toBeInTheDocument();
  });

  it("says when no cooldown ends soon", async () => {
    await renderList(ok([]));
    expect(screen.getByText(NO_COOLDOWNS)).toBeInTheDocument();
    expect(NO_COOLDOWNS).toBe("No cooldown ends in the next 30 days.");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows the load error when the request fails", async () => {
    await renderList(fail);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
