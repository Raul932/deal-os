import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CreatorSummary } from "@/lib/creators";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
const refresh = vi.fn();
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, replace }) }));

import { CreatorList } from "./CreatorList";

function creator(
  id: number,
  name: string,
  is_roster: boolean,
  extra: Partial<CreatorSummary> = {},
): CreatorSummary {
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
    platforms: ["youtube"],
    ...extra,
  };
}

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

async function list(query: Record<string, string> = {}) {
  render(await CreatorList({ searchParams: Promise.resolve(query) }));
}

const cardHrefs = () =>
  screen
    .queryAllByRole("link")
    .map((a) => a.getAttribute("href"))
    .filter((href) => href?.startsWith("/creators/"));

const PEOPLE = [
  creator(1, "Ștefan Radu", true, { active_cooldowns_count: 1, median_views_10: 50_000 }),
  creator(2, "Anda", true, { platforms: ["tiktok"], median_views_10: 900_000 }),
  creator(3, "Outsider", false, { active_cooldowns_count: 2, median_views_10: null }),
  creator(4, "ȘTEFANIA", false, { median_views_10: 300_000 }),
];

describe("CreatorList", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
    refresh.mockReset();
    replace.mockReset();
  });

  it("lists roster and market creators in two sections with their counts, fetched after io()", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok([creator(1, "Anda", true), creator(2, "Tudor", true), creator(3, "Outsider", false)]);
    });
    await list();
    expect(get).toHaveBeenCalledWith("/api/creators");
    expect(order).toEqual(["io", "get"]);
    expect(screen.getByRole("heading", { name: /^Roster/ })).toHaveTextContent(/Roster\s*· 2/);
    expect(screen.getByRole("heading", { name: /^Market creators/ })).toHaveTextContent(
      /Market creators\s*· 1/,
    );
    expect(screen.getByText("Outside creators we follow to see which brands are buying.")).toBeInTheDocument();
    expect(cardHrefs()).toEqual(["/creators/1", "/creators/2", "/creators/3"]);
    expect(screen.getByRole("status")).toHaveTextContent("3 creators of 3");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("omits the Market creators section when there are no market creators", async () => {
    get.mockResolvedValueOnce(ok([creator(1, "Anda", true)]));
    await list();
    expect(screen.queryByRole("heading", { name: /^Market creators/ })).toBeNull();
  });

  it("lists only the creators the URL's filters let through, and counts the cards shown", async () => {
    get.mockResolvedValueOnce(ok(PEOPLE));
    await list({ q: "stefan" });
    expect(cardHrefs()).toEqual(["/creators/1", "/creators/4"]);
    expect(screen.getByRole("status")).toHaveTextContent("2 creators of 4");
    expect(screen.getByRole("searchbox", { name: "Search creators" })).toHaveValue("stefan");
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeInTheDocument();
  });

  it("hides a section with no match: roster creators with an active cooldown", async () => {
    get.mockResolvedValueOnce(ok(PEOPLE));
    await list({ list: "roster", cooldown: "1" });
    expect(cardHrefs()).toEqual(["/creators/1"]);
    expect(screen.getByRole("status")).toHaveTextContent("1 creator of 4");
    expect(screen.getByRole("heading", { name: /^Roster/ })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /^Market creators/ })).toBeNull();
    expect(screen.getByRole("combobox", { name: "List" })).toHaveValue("roster");
    expect(screen.getByRole("checkbox", { name: "Active cooldown" })).toBeChecked();
  });

  it("sorts inside each section, keeping the sections", async () => {
    get.mockResolvedValueOnce(ok(PEOPLE));
    await list({ sort: "views" });
    const hrefs = (title: string) =>
      within(screen.getByRole("heading", { name: new RegExp(`^${title}`) }).closest("section")!)
        .getAllByRole("link")
        .map((a) => a.getAttribute("href"));
    expect(hrefs("Roster")).toEqual(["/creators/2", "/creators/1"]);
    expect(hrefs("Market creators")).toEqual(["/creators/4", "/creators/3"]); // no views last
    expect(screen.getByRole("status")).toHaveTextContent("4 creators of 4");
  });

  it("ignores an unknown filter value", async () => {
    get.mockResolvedValueOnce(ok(PEOPLE));
    await list({ tier: "huge" });
    expect(cardHrefs()).toHaveLength(4);
  });

  it("says No creator matches, with a link that clears the filters", async () => {
    get.mockResolvedValueOnce(ok(PEOPLE));
    await list({ q: "nobody" });
    expect(cardHrefs()).toEqual([]);
    expect(screen.getByText("No creator matches")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Clear filters" })).toHaveAttribute("href", "/creators");
    expect(screen.getByRole("status")).toHaveTextContent("0 creators of 4");
  });

  it("points to Setup when the organization has no creators", async () => {
    get.mockResolvedValueOnce(ok([]));
    await list({ q: "anda" });
    expect(screen.getByText("No creators yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Setup" })).toHaveAttribute("href", "/setup");
    expect(screen.queryByText("No creator matches")).toBeNull();
  });

  it("shows an error with Retry, and no creators, when the backend is unreachable", async () => {
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    await list();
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
    await list();
    expect(screen.getByRole("alert")).toHaveTextContent("No organization selected.");
  });
});
