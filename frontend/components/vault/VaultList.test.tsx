import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault.json";
import type { Slot } from "@/lib/production";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { VaultList } from "./VaultList";

const fixture = raw as Slot[];
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

async function renderList(data: unknown = fixture) {
  get.mockResolvedValueOnce(ok(data));
  render(await VaultList());
}

describe("VaultList", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("fetches the vault after io()", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok(fixture);
    });
    render(await VaultList());
    expect(order).toEqual(["io", "get"]);
    expect(get).toHaveBeenCalledWith("/api/vault");
  });

  it("lists every vault slot with production, scene, category, level, price and status", async () => {
    await renderList();
    const [header, ...rows] = screen.getAllByRole("row");
    expect(within(header!).getAllByRole("columnheader").map((c) => c.textContent)).toEqual([
      "Production",
      "Scene",
      "Category",
      "Level",
      "Price",
      "Status",
    ]);
    expect(rows).toHaveLength(fixture.length);
    expect(within(rows[0]!).getAllByRole("cell").map((c) => c.textContent)).toEqual([
      "Weekend la mare",
      "Scene 6 · EXT. PLAJĂ — NOAPTE",
      "soft drinks",
      "Prop",
      "€15,000",
      "Published",
    ]);
    expect(within(rows[2]!).getByText("Reserved")).toBeInTheDocument();
  });

  it("shows a dash for a slot without an integration level", async () => {
    await renderList([{ ...fixture[0]!, integration_level: null }]);
    const [, row] = screen.getAllByRole("row");
    expect(within(row!).getAllByRole("cell")[3]).toHaveTextContent("—");
  });

  it("shows the empty state with a link to Script-to-Sponsors", async () => {
    await renderList([]);
    expect(screen.getByText("No published slots yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Script-to-Sponsors/ })).toHaveAttribute("href", "/script-to-sponsors");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows LoadError when the backend fails", async () => {
    get.mockResolvedValueOnce({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await VaultList());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
