import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh }),
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

import { OfferView } from "./OfferView";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const view = (id: string) => OfferView({ params: Promise.resolve({ id }) });

beforeEach(() => get.mockReset());

describe("OfferView", () => {
  it("fetches the offer by id", async () => {
    get.mockResolvedValueOnce(ok({ ...fixture, id: 7 }));
    render(await view("7"));
    expect(get).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 7 } },
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pepsi");
  });

  it("404 → notFound", async () => {
    get.mockResolvedValueOnce({
      error: { detail: "Unknown offer: 7" },
      response: { ok: false, status: 404 },
    });
    await expect(view("7")).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("bad id → notFound", async () => {
    await expect(view("abc")).rejects.toThrow("NEXT_NOT_FOUND");
    expect(get).not.toHaveBeenCalled();
  });

  it("unreachable → LoadError", async () => {
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await view("7"));
    expect(screen.getByRole("alert")).toHaveTextContent("Can't reach the backend");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("unknown organization → LoadError, not notFound", async () => {
    get.mockResolvedValueOnce({
      error: { detail: "Unknown organization: 9" },
      response: { ok: false, status: 404 },
    });
    render(await view("7"));
    expect(screen.getByRole("alert")).toHaveTextContent("This organization no longer exists");
  });
});
