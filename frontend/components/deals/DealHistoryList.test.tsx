import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import offerFixture from "../../../contracts/mocks/offer.json";
import offersFixture from "../../../contracts/mocks/offers.json";
import type { OfferSummary } from "@/lib/deals";

const get = vi.fn();
const patch = vi.fn();
const push = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    PATCH: (...args: unknown[]) => patch(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh }) }));

import { REACH_LABEL } from "@/components/offer/ReachFigures";
import { DealHistoryList } from "./DealHistoryList";

const DEALS = offersFixture as OfferSummary[];
const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });

afterEach(() => {
  vi.resetAllMocks();
});

const rowOf = (brand: string) => {
  const row = screen.getByRole("link", { name: brand }).closest("li");
  if (!row) throw new Error(`no row for ${brand}`);
  return row;
};

async function chooseAction(user: ReturnType<typeof userEvent.setup>, brand: string, item: string) {
  await user.click(within(rowOf(brand)).getByRole("button", { name: item }));
}

describe("DealHistoryList", () => {
  it("renders one row per deal, the brand linking to its offer", () => {
    render(<DealHistoryList deals={DEALS} />);
    for (const deal of DEALS) {
      expect(screen.getByRole("link", { name: deal.brand })).toHaveAttribute("href", `/offers/${deal.id}`);
    }
    expect(within(rowOf("Pepsi")).getByText("Draft")).toBeInTheDocument();
    expect(within(rowOf("Wolt")).getByText("Radar")).toBeInTheDocument();
  });

  it("counts the rows shown in the heading, and the chips carry no numbers", () => {
    render(<DealHistoryList deals={DEALS} />);
    expect(screen.getByRole("heading", { name: "Deals · 3" })).toBeInTheDocument();
    const chips = within(screen.getByRole("group", { name: "Filter by status" })).getAllByRole("button");
    expect(chips.map((chip) => chip.textContent)).toEqual(["All", "Draft", "Sent", "Won", "Lost", "Archived"]);
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");
  });

  it("filters by status", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(screen.getByRole("button", { name: "Sent" }));
    expect(screen.getByRole("link", { name: "eMAG" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Wolt" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Deals · 1" })).toBeInTheDocument();
  });

  it("says no deal matches when the search finds nothing", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.type(screen.getByRole("searchbox", { name: "Search by brand" }), "zzz");
    expect(screen.getByText("No deal matches. Clear the search or pick another status.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Deals" })).not.toBeInTheDocument();
  });

  it("draws a budget meter, and none without a budget", () => {
    render(<DealHistoryList deals={DEALS} />);
    expect(within(rowOf("Pepsi")).getByRole("meter")).toHaveAttribute("aria-valuenow", "74");
    expect(within(rowOf("Pepsi")).getByRole("meter")).toHaveAttribute("data-state", "within");
    expect(within(rowOf("eMAG")).queryByRole("meter")).not.toBeInTheDocument();
    expect(within(rowOf("eMAG")).getByText("budget unknown")).toBeInTheDocument();
  });

  it("turns the meter red when the total is over budget", () => {
    const pepsi = DEALS[0] as OfferSummary;
    render(<DealHistoryList deals={[{ ...pepsi, total_eur: 50_000, budget_eur: 40_000 }]} />);
    expect(within(rowOf("Pepsi")).getByRole("meter")).toHaveAttribute("data-state", "over");
  });

  it("shows the source and the creators in and blocked, the blocked count red above 0", () => {
    const pepsi = DEALS[0] as OfferSummary;
    render(<DealHistoryList deals={[{ ...pepsi, included_count: 5, blocked_count: 2 }]} />);
    expect(within(rowOf("Pepsi")).getByText("Brief")).toBeInTheDocument();
    expect(within(rowOf("Pepsi")).getByText("2 blocked")).toHaveClass("text-block");
  });

  it("shows the projected views and the offer CPM on one line (#131)", () => {
    render(<DealHistoryList deals={DEALS} />);
    const reach = within(rowOf("Pepsi")).getByText("2.5M views · €11.94 CPM");
    // S1: the list says these are a projection, like every other place that shows them.
    expect(reach).toHaveAttribute("title", REACH_LABEL);
  });

  it("says 0 views and no CPM for a deal with no included creator", () => {
    const pepsi = DEALS[0] as OfferSummary;
    render(<DealHistoryList deals={[{ ...pepsi, included_count: 0, projected_views: 0, cpm_eur: null }]} />);
    expect(within(rowOf("Pepsi")).getByText("0 views · no CPM")).toBeInTheDocument();
    expect(within(rowOf("Pepsi")).getByText(/^0 in ·/)).toBeInTheDocument();
  });

  it("opens the earlier runs with their links", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    expect(screen.queryByRole("link", { name: "#4" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "1 earlier run" }));
    expect(screen.getByRole("link", { name: "#4" })).toHaveAttribute("href", "/offers/4");
  });

  it("archives: one PATCH, then the row goes", async () => {
    patch.mockResolvedValue(ok(offerFixture));
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await chooseAction(user, "Pepsi", "Archive");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument());
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 7 } },
      body: { archived: true },
      signal: expect.any(AbortSignal),
    });
    expect(screen.getByRole("heading", { name: "Deals · 2" })).toBeInTheDocument();
  });

  it("keeps the row and shows an alert when archiving fails", async () => {
    patch.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await chooseAction(user, "Pepsi", "Archive");
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend answered with an error (500).");
    expect(screen.getByRole("link", { name: "Pepsi" })).toBeInTheDocument();
  });

  it("loads archived deals on the Archived chip, with Restore", async () => {
    const archived = [{ ...DEALS[1], brand: "Kaufland", id: 3, archived_at: "2026-12-12T11:00:00Z" }];
    get.mockResolvedValueOnce(ok(archived)).mockResolvedValueOnce(ok([]));
    patch.mockResolvedValue(ok(offerFixture));
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(screen.getByRole("button", { name: "Archived" }));
    expect(await screen.findByRole("link", { name: "Kaufland" })).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("/api/offers", {
      params: { query: { archived: true } },
      signal: expect.any(AbortSignal),
    });
    expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument();
    // In the Archived view the pill reads "Archived".
    expect(within(rowOf("Kaufland")).getByText("Archived")).toHaveAttribute("data-status", "archived");
    await chooseAction(user, "Kaufland", "Restore");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Kaufland" })).not.toBeInTheDocument());
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 3 } },
      body: { archived: false },
      signal: expect.any(AbortSignal),
    });
    expect(refresh).toHaveBeenCalled();
  });

  it("brings a restored deal back into the live list in the same visit", async () => {
    const pepsi = { ...DEALS[0], archived_at: "2026-12-12T11:00:00Z" };
    get.mockResolvedValueOnce(ok([pepsi])).mockResolvedValueOnce(ok([]));
    patch.mockResolvedValue(ok(offerFixture));
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await chooseAction(user, "Pepsi", "Archive");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Archived" }));
    await chooseAction(user, "Pepsi", "Restore");
    await waitFor(() => expect(screen.getByText("No archived deals.")).toBeInTheDocument());
    // Both lists were reloaded: the archived one a second time, the live one by a refresh.
    expect(get).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByRole("link", { name: "Pepsi" })).toBeInTheDocument();
  });

  it("\"Edit brief and run again\" opens the Deal Room filled from that deal", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(within(rowOf("Pepsi")).getByRole("button", { name: "Edit brief and run again" }));
    expect(push).toHaveBeenCalledWith("/deal-room?from=7");
  });

  it("keeps the Archived chip when there are no live deals", async () => {
    get.mockResolvedValue(ok([{ ...DEALS[1], brand: "Kaufland", id: 3, archived_at: "2026-12-12T11:00:00Z" }]));
    const user = userEvent.setup();
    render(<DealHistoryList deals={[]} />);
    expect(screen.getByText("No deals yet. Paste a brief above to build the first offer.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Archived" }));
    expect(await screen.findByRole("link", { name: "Kaufland" })).toBeInTheDocument();
  });

  it("shows only the error when the archived list fails to load", async () => {
    get.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(screen.getByRole("button", { name: "Archived" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("No archived deals.")).not.toBeInTheDocument();
  });
});
