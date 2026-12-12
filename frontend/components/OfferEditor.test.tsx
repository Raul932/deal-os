import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import type { Offer } from "@/lib/offer-state";

const patch = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));

import { OfferEditor } from "./OfferEditor";

/** As saved: Ioana removed, total €29,500.00. */
const saved = fixture as Offer;
/** The run's offer, no saved edits: total €31,900.00, Sorina left out at the run. */
const runOffer: Offer = { ...saved, edits: {}, status: "draft" };

const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });
const total = () => within(screen.getByRole("complementary", { name: "Offer totals" }));
const region = (name: RegExp) => within(screen.getByRole("region", { name }));
const switchFor = (name: string) => screen.getByRole("switch", { name: `Include ${name} in offer` });

afterEach(() => {
  vi.restoreAllMocks();
  patch.mockReset();
});

describe("OfferEditor: layout", () => {
  it("a radar offer shows the Radar tag", () => {
    render(<OfferEditor offer={{ ...runOffer, source: "radar" }} />);
    const header = screen.getByRole("heading", { level: 1 }).closest("header")!;
    expect(within(header).getByText("Radar")).toBeInTheDocument();
  });

  it("links to the brief form filled from this offer, to run it again", () => {
    render(<OfferEditor offer={{ ...runOffer, id: 40 }} />);
    const header = screen.getByRole("heading", { level: 1 }).closest("header")!;
    expect(within(header).getByRole("link", { name: "Edit brief and run again" })).toHaveAttribute(
      "href",
      "/deal-room?from=40",
    );
  });

  it("a brief offer has no Radar tag", () => {
    render(<OfferEditor offer={runOffer} />);
    expect(screen.queryByText("Radar")).toBeNull();
  });

  it("renders the brief and the three regions", () => {
    render(<OfferEditor offer={saved} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Pepsi");
    expect(screen.getByRole("region", { name: "The brief" })).toHaveTextContent("Coca-Cola · 60-day cooldown");
    const inOffer = region(/In the offer/);
    expect(inOffer.getByText("Tudor Pavel (mock)")).toBeInTheDocument();
    expect(inOffer.queryByText("Ioana Radu (mock)")).toBeNull();
    const bench = region(/Bench/);
    expect(bench.getByText("Ioana Radu (mock)")).toBeInTheDocument();
    expect(bench.getByText("Sorina Vlad (mock)")).toBeInTheDocument();
    const blocked = region(/Blocked/);
    expect(blocked.getByText("Anda Ionescu (mock)")).toBeInTheDocument();
    expect(blocked.queryByRole("switch")).toBeNull();
  });

  it("starts at the saved offer, its total equal to the backend's saved total", () => {
    render(<OfferEditor offer={saved} />);
    expect(total().getByText("€29,500.00")).toBeInTheDocument();
    expect(total().getByText("All changes saved")).toBeInTheDocument();
    expect(screen.getAllByRole("switch")).toHaveLength(3);
  });

  it("shows the activity newest first", () => {
    render(<OfferEditor offer={saved} />);
    const items = within(screen.getByRole("region", { name: "Activity" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Status set to Sent");
  });

  it("an offer with nothing editable shows an empty state", () => {
    const allBlocked: Offer = {
      ...runOffer,
      tier1: {
        ...runOffer.tier1,
        creators: runOffer.tier1.creators.map((c) => ({ ...c, severity: "hard_block" as const })),
        total_eur: 0,
      },
    };
    render(<OfferEditor offer={allBlocked} />);
    expect(screen.getByText("No creators fit this brief")).toBeInTheDocument();
    expect(total().getByText("€0.00")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("region", { name: /Bench/ })).toBeNull();
  });
});

describe("OfferEditor: edits on the client", () => {
  it("switching a creator off moves it to the Bench and lowers the total without a request", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<OfferEditor offer={runOffer} />);
    expect(total().getByText("€31,900.00")).toBeInTheDocument();

    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(region(/In the offer/).queryByText("Mara Stan (mock)")).toBeNull();
    expect(region(/Bench/).getByText("Mara Stan (mock)")).toBeInTheDocument();
    expect(total().getByText("€27,400.00")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("slider", { name: "CPM for Tudor Pavel (mock)" }), {
      target: { value: "12.5" },
    });
    expect(total().getByText("€29,450.00")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(patch).not.toHaveBeenCalled();
  });

  it("Add brings a Bench creator back and returns to the backend total", async () => {
    render(<OfferEditor offer={runOffer} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Add Mara Stan (mock) to the offer" }));
    expect(region(/In the offer/).getByText("Mara Stan (mock)")).toBeInTheDocument();
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
    expect(total().getByText("All changes saved")).toBeInTheDocument();
  });

  it("a Bench line shows what adding does to the budget", () => {
    render(<OfferEditor offer={runOffer} />);
    // €40,000 − (€31,900 + Sorina's €15,000).
    expect(region(/Bench/).getByText("€6,900.00 over budget")).toBeInTheDocument();
  });

  it("Discard returns to the last save", async () => {
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(total().getByText("1 unsaved change")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(total().getByText("€29,500.00")).toBeInTheDocument();
    expect(total().getByText("All changes saved")).toBeInTheDocument();
  });

  it("Back to the run's offer brings back the run's creators, unsaved", async () => {
    render(<OfferEditor offer={saved} />);
    await userEvent.click(screen.getByRole("button", { name: "Back to the run's offer" }));
    expect(region(/In the offer/).getByText("Ioana Radu (mock)")).toBeInTheDocument();
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
    expect(total().getByText("1 unsaved change")).toBeInTheDocument();
  });
});

describe("OfferEditor: saving", () => {
  it("Save sends the edits once, then all changes are saved", async () => {
    const edits = { "5": { included: false }, "3": { included: false } };
    patch.mockResolvedValue(ok({ ...saved, edits }));
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(total().getByText("All changes saved")).toBeInTheDocument());
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 1 } },
      body: { edits },
    });
    expect(total().getByText("€25,000.00")).toBeInTheDocument();
    expect(region(/Bench/).getByText("Mara Stan (mock)")).toBeInTheDocument();
  });

  it("a refused save keeps the edits on screen and shows why", async () => {
    patch.mockResolvedValue({
      error: { detail: "3 cannot be edited in this offer" },
      response: new Response(null, { status: 422 }),
    });
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: 3 cannot be edited in this offer");
    expect(total().getByText("1 unsaved change")).toBeInTheDocument();
    expect(region(/Bench/).getByText("Mara Stan (mock)")).toBeInTheDocument();
  });

  it("changing the status saves it", async () => {
    const events = [...saved.events, { at: "2026-12-12T12:00:00Z", kind: "status" as const, detail: "Status set to Won" }];
    patch.mockResolvedValue(ok({ ...runOffer, status: "won", events }));
    render(<OfferEditor offer={runOffer} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Status" }), "won");
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: 1 } },
      body: { status: "won" },
    });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Status" })).toHaveValue("won"));
    expect(within(screen.getByRole("region", { name: "Activity" })).getAllByRole("listitem")[0]).toHaveTextContent(
      "Status set to Won",
    );
  });

  it("a failed status change puts the select back and shows the error", async () => {
    patch.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    render(<OfferEditor offer={runOffer} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Status" }), "won");
    expect(await screen.findByRole("alert")).toHaveTextContent("Status not changed.");
    expect(screen.getByRole("combobox", { name: "Status" })).toHaveValue("draft");
  });
});

describe("OfferEditor: tiers", () => {
  it("starts on Tier 1 without the Tier 2 sections", () => {
    render(<OfferEditor offer={runOffer} />);
    expect(screen.getByRole("radio", { name: "Tier 1" })).toBeChecked();
    expect(screen.queryByRole("heading", { name: /Vault slots/ })).toBeNull();
  });

  it("switches to Tier 2: creators, slots, events and the backend's Tier 2 total", async () => {
    render(<OfferEditor offer={runOffer} />);
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(screen.getByRole("radio", { name: "Tier 2" })).toBeChecked();
    expect(screen.getAllByRole("switch")).toHaveLength(4);
    expect(screen.getByRole("heading", { name: "Vault slots · 1" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Owned events · 1" })).toBeInTheDocument();
    expect(total().getByText("Tier 2 total")).toBeInTheDocument();
    expect(total().getByText("€66,900.00")).toBeInTheDocument();
  });

  it("keeps creator edits across tiers", async () => {
    render(<OfferEditor offer={runOffer} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(total().getByText("€27,400.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(total().getByText("€62,400.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Tier 1" }));
    expect(total().getByText("€27,400.00")).toBeInTheDocument();
  });

  it("moves between tiers with the arrow keys", async () => {
    render(<OfferEditor offer={runOffer} />);
    screen.getByRole("radio", { name: "Tier 1" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "Tier 2" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Tier 2" })).toHaveFocus();
  });

  it("says so when Tier 2 adds nothing", async () => {
    render(<OfferEditor offer={{ ...runOffer, tier2: { ...runOffer.tier2, slots: [], internal_assets: [] } }} />);
    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(screen.getByText("No Vault slots or owned events fit this brief's Tier 2 budget")).toBeInTheDocument();
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
  });
});
