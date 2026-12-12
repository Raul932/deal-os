import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { VaultView } from "./VaultView";

const fixture = raw as VaultOverview;
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

describe("VaultView", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("fetches the overview after io() and shows the board", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok(fixture);
    });
    render(await VaultView());
    expect(order).toEqual(["io", "get"]);
    expect(get).toHaveBeenCalledWith("/api/vault/overview");
    expect(get).toHaveBeenCalledWith("/api/categories");
    expect(screen.getByRole("button", { name: /^Reserved/ })).toBeInTheDocument();
  });

  it("shows the empty state with a link to Script-to-Sponsors, and Add an asset", async () => {
    get.mockResolvedValueOnce(ok({ ...fixture, slots: [], assets: [] }));
    render(await VaultView());
    expect(screen.getByText("No published slots yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Script-to-Sponsors" })).toHaveAttribute(
      "href",
      "/script-to-sponsors",
    );
    expect(screen.getByRole("button", { name: "Add an asset" })).toBeInTheDocument();
  });

  it("shows LoadError when the backend fails", async () => {
    get.mockResolvedValueOnce({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await VaultView());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
