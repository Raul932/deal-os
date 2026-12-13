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
  const row = screen.getByRole("link", { name: brand }).closest("tr");
  if (!row) throw new Error(`no row for ${brand}`);
  return row;
};

async function chooseAction(user: ReturnType<typeof userEvent.setup>, brand: string, id: number, item: string) {
  await user.click(screen.getByRole("button", { name: `Actions for ${brand} #${id}` }));
  await user.click(await screen.findByRole("menuitem", { name: item }));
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

  it("shows the counts on the status chips", () => {
    render(<DealHistoryList deals={DEALS} />);
    expect(screen.getByRole("button", { name: "All 3" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Draft 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lost 0" })).toBeInTheDocument();
  });

  it("filters by status", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(screen.getByRole("button", { name: "Sent 1" }));
    expect(screen.getByRole("link", { name: "eMAG" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Wolt" })).not.toBeInTheDocument();
  });

  it("says no deal matches when the search finds nothing", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.type(screen.getByRole("searchbox", { name: "Search a brand" }), "zzz");
    expect(screen.getByText("No deal matches. Clear the search or pick another status.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("draws a budget meter, and none without a budget", () => {
    render(<DealHistoryList deals={DEALS} />);
    expect(within(rowOf("Pepsi")).getByRole("meter")).toHaveAttribute("aria-valuenow", "74");
    expect(within(rowOf("eMAG")).queryByRole("meter")).not.toBeInTheDocument();
  });

  it("has a Reach column with the projected views and the offer CPM (#131)", () => {
    render(<DealHistoryList deals={DEALS} />);
    expect(screen.getByRole("columnheader", { name: "Reach" })).toBeInTheDocument();
    // S1: the list says these are a projection, like every other place that shows them.
    expect(screen.getByRole("columnheader", { name: "Reach" })).toHaveAttribute("title", REACH_LABEL);
    expect(within(rowOf("Pepsi")).getByText("2.5M views")).toBeInTheDocument();
    expect(within(rowOf("Pepsi")).getByText("€11.94 CPM")).toBeInTheDocument();
  });

  it("says 0 views and no CPM for a deal with no included creator", () => {
    const pepsi = DEALS[0] as OfferSummary;
    render(<DealHistoryList deals={[{ ...pepsi, included_count: 0, projected_views: 0, cpm_eur: null }]} />);
    expect(within(rowOf("Pepsi")).getByText("0 views")).toBeInTheDocument();
    expect(within(rowOf("Pepsi")).getByText("no CPM")).toBeInTheDocument();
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
    await chooseAction(user, "Pepsi", 7, "Archive");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument());
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 7 } },
      body: { archived: true },
      signal: expect.any(AbortSignal),
    });
    expect(screen.getByRole("button", { name: "All 2" })).toBeInTheDocument();
  });

  it("keeps the row and shows an alert when archiving fails", async () => {
    patch.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await chooseAction(user, "Pepsi", 7, "Archive");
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
    await chooseAction(user, "Kaufland", 3, "Restore");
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
    await chooseAction(user, "Pepsi", 7, "Archive");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Pepsi" })).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Archived" }));
    await chooseAction(user, "Pepsi", 7, "Restore");
    await waitFor(() => expect(screen.getByText("No archived deals.")).toBeInTheDocument());
    // Both lists were reloaded: the archived one a second time, the live one by a refresh.
    expect(get).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "All 3" }));
    expect(screen.getByRole("link", { name: "Pepsi" })).toBeInTheDocument();
  });

  it("\"Edit brief and run again\" opens the Deal Room filled from that deal", async () => {
    const user = userEvent.setup();
    render(<DealHistoryList deals={DEALS} />);
    await user.click(screen.getByRole("button", { name: "Actions for Pepsi #7" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit brief and run again" }));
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
