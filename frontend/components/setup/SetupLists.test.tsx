import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import entities from "../../../contracts/mocks/entities.json";
import type { Sponsor } from "@/lib/setup";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

vi.mock("./AddSponsor", () => ({
  AddSponsor: ({ knownCategories }: { knownCategories: string[] }) => (
    <p data-testid="add-sponsor">{knownCategories.join("|")}</p>
  ),
}));

import { BrandList } from "./BrandList";
import { SetupCreatorList } from "./SetupCreatorList";
import { SponsorList } from "./SponsorList";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = (status: number) => ({ error: { detail: "boom" }, response: { ok: false, status } });

function sponsor(id: number, brand: string, competitors: string[]): Sponsor {
  return {
    id,
    brand,
    category: "soft_drinks",
    competitors,
    adjacent_categories: [],
    cooldown_days: 60,
    budget_tier: "mid",
    is_ecosystem_partner: false,
    name_variants: [],
    is_roster_sponsor: true,
    roster_paid_posts: 4,
  };
}

afterEach(() => vi.clearAllMocks());

describe("BrandList", () => {
  it("lists the own brands with their kind", async () => {
    get.mockResolvedValue(ok(entities));
    render(await BrandList());
    expect(get).toHaveBeenCalledWith("/api/entities");
    expect(screen.getByRole("heading", { name: "Your brands 3" })).toBeInTheDocument();
    expect(screen.getByText("Global Records")).toBeInTheDocument();
    expect(screen.getByText("Label")).toBeInTheDocument();
    expect(screen.getByText("Production company")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete Global Records" })).toBeInTheDocument();
  });

  it("says when there are none", async () => {
    get.mockResolvedValue(ok([]));
    render(await BrandList());
    expect(screen.getByText("No own brands yet.")).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    get.mockResolvedValue(fail(500));
    render(await BrandList());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("marks the request as IO before calling the backend", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok([]);
    });
    render(await BrandList());
    expect(order).toEqual(["io", "get"]);
  });
});

describe("SponsorList", () => {
  it("shows three competitors, then the rest as +N, and the cooldown", async () => {
    get.mockResolvedValue(ok([sponsor(1, "Pepsi", ["Coca-Cola", "Fanta", "Dorna", "Sprite", "7Up"])]));
    render(await SponsorList());
    expect(get).toHaveBeenCalledWith("/api/sponsors");
    expect(screen.getByText("Pepsi")).toBeInTheDocument();
    expect(screen.getByText(/Coca-Cola, Fanta, Dorna/)).toHaveTextContent("+2");
    expect(screen.queryByText(/Sprite/)).toBeNull();
    expect(screen.getByText("60 days cooldown")).toBeInTheDocument();
    expect(screen.getByText("4 paid posts")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete Pepsi" })).toBeInTheDocument();
  });

  it("puts the add form above the list with the distinct categories", async () => {
    get.mockResolvedValue(ok([sponsor(1, "Pepsi", []), sponsor(2, "Fanta", [])]));
    render(await SponsorList());
    expect(screen.getByTestId("add-sponsor")).toHaveTextContent(/^soft_drinks$/);
  });

  it("says when there are none, with the add form still there", async () => {
    get.mockResolvedValue(ok([]));
    render(await SponsorList());
    expect(screen.getByTestId("add-sponsor")).toBeInTheDocument();
    expect(screen.getByText("No sponsors yet.")).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    get.mockResolvedValue(fail(500));
    render(await SponsorList());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});

describe("SponsorList import", () => {
  it("offers a sponsor CSV import", async () => {
    get.mockResolvedValue(ok([]));
    render(await SponsorList());
    expect(screen.getByRole("button", { name: "Import sponsors from CSV" })).toBeInTheDocument();
  });
});

describe("SetupCreatorList", () => {
  it("reads the creators and the own brands and lists the creators", async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve(
        path === "/api/creators"
          ? ok([
              { id: 1, name: "Ana", is_roster: true, handles: {}, index_status: "ready", paid_exposures_count: 0, active_cooldowns_count: 0 },
              { id: 2, name: "Bogdan", is_roster: false, handles: {}, index_status: "ready", paid_exposures_count: 0, active_cooldowns_count: 0 },
            ])
          : ok(entities),
      ),
    );
    render(await SetupCreatorList());
    expect(get).toHaveBeenCalledWith("/api/creators");
    expect(get).toHaveBeenCalledWith("/api/entities");
    expect(screen.getByText("Ana").closest("li")).toHaveTextContent("Roster");
    expect(screen.getByText("Bogdan").closest("li")).toHaveTextContent("Market creator");
    expect(screen.getByRole("option", { name: "Global Records" })).toBeInTheDocument();
  });

  it("says when there are none", async () => {
    get.mockResolvedValue(ok([]));
    render(await SetupCreatorList());
    expect(screen.getByText("No creators yet. Add one above or import a CSV.")).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    get.mockResolvedValue(fail(500));
    render(await SetupCreatorList());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
