import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import { categoryLabel } from "@/lib/creator-pricing";

const serverGet = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => serverGet(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

// The browser client the filled form reads the categories and the catalog with.
const clientGet = vi.fn();
const clientPost = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: { GET: (...args: unknown[]) => clientGet(...args), POST: (...args: unknown[]) => clientPost(...args) },
  };
});

import { BriefIntakeFromOffer } from "./BriefIntakeFromOffer";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const view = (query: Record<string, string | string[] | undefined>) =>
  BriefIntakeFromOffer({ searchParams: Promise.resolve(query) });

beforeEach(() => {
  serverGet.mockReset();
  clientPost.mockReset();
  clientGet.mockReset();
  clientGet.mockImplementation((path: string) =>
    Promise.resolve(ok(path === "/api/categories" ? ["soft_drinks", "beer"] : [])),
  );
});

describe("BriefIntakeFromOffer", () => {
  it("opens the form filled from the offer, with no parse request", async () => {
    serverGet.mockResolvedValueOnce(ok({ ...fixture, id: 40 }));
    render(await view({ from: "40" }));
    expect(serverGet).toHaveBeenCalledWith("/api/offers/{offer_id}", { params: { path: { offer_id: 40 } } });
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue(fixture.brand);
    const competitors = screen.getByRole("group", { name: "Competitors" });
    for (const name of fixture.competitors) expect(within(competitors).getByText(name)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeInTheDocument();
    expect(clientPost).not.toHaveBeenCalled();
    // The origin reaches the form: its note names the offer.
    expect(screen.getByText("Brief of offer #40 · check and edit before running")).toBeInTheDocument();
  });

  it("an unknown offer gives the empty Deal Room", async () => {
    serverGet.mockResolvedValueOnce({ error: { detail: "Unknown offer: 999" }, response: { ok: false, status: 404 } });
    render(await view({ from: "999" }));
    expect(screen.getByRole("textbox", { name: "Brief" })).toHaveValue("");
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
  });

  it("a backend failure gives the empty Deal Room", async () => {
    serverGet.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await view({ from: "40" }));
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
  });

  it("no id or a bad one reads nothing", async () => {
    for (const query of [{}, { from: "abc" }, { from: ["40", "41"] }, { from: "0" }]) {
      const { unmount } = render(await view(query));
      expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
      unmount();
    }
    expect(serverGet).not.toHaveBeenCalled();
  });

  it("a Vault link opens a new brief with its brand and category, with no parse request", async () => {
    serverGet.mockResolvedValueOnce(ok([]));
    clientGet.mockImplementation((path: string) =>
      Promise.resolve(ok(path === "/api/categories" ? ["soft_drinks", "food_delivery"] : [])),
    );
    render(await view({ brand: "Bolt Food", category: "food_delivery" }));
    expect(serverGet).toHaveBeenCalledWith("/api/sponsors", { params: { query: { include_market: true } } });
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("Bolt Food");
    expect(await screen.findByRole("option", { name: categoryLabel("food_delivery") })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Category" })).toHaveValue("food_delivery");
    expect(screen.getByText("New brief for Bolt Food · check and edit before running")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeInTheDocument();
    expect(clientPost).not.toHaveBeenCalled();
  });

  it("a Vault link still opens when the catalog cannot be read", async () => {
    serverGet.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await view({ brand: "Bolt Food", category: "food_delivery" }));
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("Bolt Food");
  });

  it("an offer id wins over a Vault brand", async () => {
    serverGet.mockResolvedValueOnce(ok({ ...fixture, id: 40 }));
    render(await view({ from: "40", brand: "Bolt Food", category: "food_delivery" }));
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue(fixture.brand);
  });
});
