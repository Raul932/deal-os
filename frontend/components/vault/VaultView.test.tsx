import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import sponsors from "../../../contracts/mocks/sponsors.json";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
// The browser client, for the preview's product-image check: it never answers here.
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { GET: vi.fn(() => new Promise(() => {})), POST: vi.fn(), PATCH: vi.fn() },
}));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { VaultView } from "./VaultView";

const fixture = raw as VaultOverview;
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const failed = { error: { detail: "boom" }, response: { ok: false, status: 500 } };

/** The overview answers `overview`, the sponsor catalog `catalog`. */
function answer(overview: unknown, catalog: unknown = ok(sponsors)) {
  get.mockImplementation(async (path: string) => {
    if (path === "/api/categories") return ok([]);
    return path === "/api/sponsors" ? catalog : overview;
  });
}

const previewBrands = () =>
  within(screen.getByRole("combobox", { name: "Brand for the preview" }))
    .getAllByRole("option")
    .map((o) => o.textContent);

describe("VaultView", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("fetches the overview and the sponsor catalog after io() and shows the board", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementation(async (path: string) => {
      order.push(path);
      return ok(path === "/api/sponsors" ? sponsors : fixture);
    });
    render(await VaultView());
    expect(order).toEqual(["io", "/api/vault/overview", "/api/sponsors", "/api/categories"]);
    expect(get).toHaveBeenCalledWith("/api/sponsors", { params: { query: { include_market: true } } });
    expect(screen.getByRole("button", { name: /^Reserved/ })).toBeInTheDocument();
    // Slot 7 suggests Coca-Cola; Pepsi is blocked on it, so only its existing preview lists it.
    expect(previewBrands()).toEqual(["Coca-Cola", "Pepsi", "Other brand…"]);
  });

  it("still shows the board when the sponsor catalog fails", async () => {
    answer(ok(fixture), failed);
    render(await VaultView());
    expect(screen.getByRole("button", { name: /^Reserved/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(previewBrands()).toEqual(["Coca-Cola", "Pepsi", "Other brand…"]);
  });

  it("shows the empty state with a link to Script-to-Sponsors, and Add an asset", async () => {
    answer(ok({ ...fixture, slots: [], assets: [] }));
    render(await VaultView());
    expect(screen.getByText("No published slots yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Script-to-Sponsors" })).toHaveAttribute(
      "href",
      "/script-to-sponsors",
    );
    expect(screen.getByRole("button", { name: "Add an asset" })).toBeInTheDocument();
  });

  it("shows LoadError when the backend fails", async () => {
    answer(failed);
    render(await VaultView());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
