import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import prospects from "../../../contracts/mocks/star_prospects.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { FutureStars } from "./FutureStars";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = { error: { detail: "boom" }, response: { ok: false, status: 500 } };

async function renderTab(data: unknown = prospects, filter: "all" | "shortlisted" = "all") {
  get.mockResolvedValue(ok(data));
  render(await FutureStars({ filter }));
}

const card = (name: string) => screen.getByRole("heading", { level: 3, name }).closest("li")!;

describe("FutureStars", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("reads the prospects after io()", async () => {
    await renderTab();
    expect(io).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/radar/future-stars/prospects");
  });

  it("shows each prospect with platform, handle link, followers and found-via links", async () => {
    await renderTab();
    const ana = within(card("Ana Popescu (mock)"));
    expect(ana.getByText("TikTok")).toBeInTheDocument();
    expect(ana.getByRole("link", { name: /@ana\.popescu\.mock/ })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/@ana.popescu.mock",
    );
    expect(ana.getByText("42k followers")).toBeInTheDocument();
    const found = ana.getByRole("link", { name: /#romania/ });
    expect(found).toHaveAttribute("href", prospects[0]!.reasons[1]!.evidence_url);
    expect(found).toHaveAttribute("target", "_blank");
    expect(ana.getByRole("link", { name: /“vlog romania” on TikTok/ })).toBeInTheDocument();
    expect(within(card("Cristi Râde (mock)")).getByText("Followers unknown")).toBeInTheDocument();
  });

  it("labels a language-only Romanian as an estimate and a country match as confirmed", async () => {
    await renderTab();
    expect(within(card("Ana Popescu (mock)")).getByText("Romanian (confirmed by country)")).toBeInTheDocument();
    const estimated = prospects.find((p) => p.romanian_by === "language")!;
    expect(within(card(estimated.name)).getByText("Romanian (estimated from language)")).toBeInTheDocument();
  });

  it("marks the shortlisted with their note and counts both filters", async () => {
    await renderTab();
    const mihai = within(card("Mihai Joacă (mock)"));
    expect(mihai.getByText("Shortlisted")).toBeInTheDocument();
    expect(mihai.getByText("Gaming, fast growth: contact this week")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All (3)" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Shortlisted (1)" })).toHaveAttribute(
      "href",
      "/radar?tab=future-stars&filter=shortlisted",
    );
  });

  it("filters to the shortlisted", async () => {
    await renderTab(prospects, "shortlisted");
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Mihai Joacă (mock)",
    ]);
    expect(screen.getByRole("link", { name: "Shortlisted (1)" })).toHaveAttribute("aria-current", "page");
  });

  it("says ranking and brand safety are coming next, and shows no score", async () => {
    await renderTab();
    expect(screen.getByText(/Ranking and brand-safety check: coming next/)).toBeInTheDocument();
    expect(screen.queryByText(/Score/)).not.toBeInTheDocument();
  });

  it("has Discover in the tab", async () => {
    await renderTab();
    expect(screen.getByRole("button", { name: "Discover" })).toBeInTheDocument();
  });

  it("shows the empty state with no prospects", async () => {
    await renderTab([]);
    expect(screen.getByText("No prospects yet.")).toBeInTheDocument();
  });

  it("shows the load error, never stand-in data", async () => {
    get.mockResolvedValue(fail);
    render(await FutureStars({ filter: "all" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 3 })).not.toBeInTheDocument();
  });
});
