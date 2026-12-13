import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import fixture from "../../contracts/mocks/offer.json";
import { NO_TERMS } from "@/lib/deal-terms";
import type { Offer } from "@/lib/offer-state";

const patch = vi.fn();
const post = vi.fn();
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    PATCH: (...args: unknown[]) => patch(...args),
    POST: (...args: unknown[]) => post(...args),
  },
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
  post.mockReset();
  refresh.mockReset();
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

  it("the header writes a pitch for this offer (#37)", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<OfferEditor offer={{ ...runOffer, id: 40 }} />);
    const header = within(screen.getByRole("heading", { level: 1 }).closest("header")!);
    await userEvent.click(header.getByRole("button", { name: `Write pitch for ${runOffer.brand}` }));
    expect(await screen.findByText("Writing the pitch…")).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith("/api/pitches", expect.objectContaining({ body: { offer_id: 40 } }));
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

  it("shows the run's selection note under In the offer", () => {
    const { unmount } = render(<OfferEditor offer={{ ...runOffer, selection_note: "No strong fit: these are the closest" }} />);
    expect(region(/In the offer/).getByText("No strong fit: these are the closest")).toBeInTheDocument();
    unmount();
    render(<OfferEditor offer={{ ...runOffer, selection_note: null }} />);
    expect(screen.queryByText(/No strong fit/)).toBeNull();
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

  it("Write pitch waits for a save: disabled with a note while edits are unsaved (#37)", async () => {
    render(<OfferEditor offer={saved} />);
    const button = screen.getByRole("button", { name: `Write pitch for ${saved.brand}` });
    expect(button).toBeEnabled();
    expect(screen.queryByText(/the pitch uses the last saved offer/)).not.toBeInTheDocument();
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(button).toBeDisabled();
    expect(screen.getByText("Save first: the pitch uses the last saved offer.")).toBeInTheDocument();
    expect(button).toHaveAccessibleDescription("Save first: the pitch uses the last saved offer.");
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
      body: { edits, terms: NO_TERMS },
      signal: expect.any(AbortSignal),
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
      signal: expect.any(AbortSignal),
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

describe("OfferEditor: base-fee creators", () => {
  it("shows a fee editor, not the CPM slider, and saves fee_eur", async () => {
    const edits = { "5": { included: false }, "10": { included: true, fee_eur: 5000 } };
    patch.mockResolvedValue(ok({ ...saved, edits }));
    render(<OfferEditor offer={saved} />);
    expect(screen.queryByRole("slider", { name: "CPM for Sorina Vlad (mock)" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add Sorina Vlad (mock) to the offer" }));
    expect(screen.queryByRole("slider", { name: "CPM for Sorina Vlad (mock)" })).toBeNull();
    const fee = screen.getByRole("spinbutton", { name: "Base fee for Sorina Vlad (mock)" });
    fireEvent.change(fee, { target: { value: "5000" } });
    // 5000 × 1.5 replaces Sorina's 15000: 29500 + 7500.
    expect(total().getByText("€37,000.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(total().getByText("All changes saved")).toBeInTheDocument());
    expect(patch.mock.calls[0]?.[1].body).toEqual({ edits, terms: NO_TERMS });
  });

  it("a saved fee shows on load and total equals the backend's, and survives another save", async () => {
    const edits = { "5": { included: false }, "10": { included: true, fee_eur: 5000 } };
    const withFee: Offer = { ...saved, edits };
    patch.mockResolvedValue(ok(withFee));
    render(<OfferEditor offer={withFee} />);
    expect(total().getByText("€37,000.00")).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Base fee for Sorina Vlad (mock)" })).toHaveValue(5000);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patch).toHaveBeenCalled());
    expect(patch.mock.calls[0]?.[1].body.edits["10"]).toEqual({ included: true, fee_eur: 5000 });
  });
});

describe("OfferEditor: robustness", () => {
  it("edits made while a save is in flight stay unsaved", async () => {
    let resolve: (v: unknown) => void = () => {};
    patch.mockReturnValue(new Promise((r) => (resolve = r)));
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(switchFor("Tudor Pavel (mock)"));
    resolve(ok({ ...saved, edits: { "5": { included: false }, "3": { included: false } } }));
    await waitFor(() => expect(total().getByText("1 unsaved change")).toBeInTheDocument());
    expect(region(/Bench/).getByText("Tudor Pavel (mock)")).toBeInTheDocument();
    expect(refresh).toHaveBeenCalled();
  });

  it("a double click on Save sends one request", async () => {
    patch.mockReturnValue(new Promise(() => {}));
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    const button = screen.getByRole("button", { name: "Save" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(patch).toHaveBeenCalledTimes(1);
  });

  it("refreshes the router after a status change", async () => {
    patch.mockResolvedValue(ok({ ...runOffer, status: "won" }));
    render(<OfferEditor offer={runOffer} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Status" }), "won");
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  });

  it("rebuilds from a new offer when nothing is unsaved, and keeps unsaved edits otherwise", async () => {
    const { rerender } = render(<OfferEditor offer={saved} />);
    const next: Offer = { ...saved, edits: {}, status: "lost" };
    rerender(<OfferEditor offer={next} />);
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
    await userEvent.click(switchFor("Mara Stan (mock)"));
    rerender(<OfferEditor offer={saved} />);
    expect(total().getByText("1 unsaved change")).toBeInTheDocument();
    expect(total().getByText("€27,400.00")).toBeInTheDocument();
  });

  it("aborts a save in flight when the page goes away", async () => {
    patch.mockReturnValue(new Promise(() => {}));
    const { unmount } = render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const signal = patch.mock.calls[0]?.[1].signal as AbortSignal;
    expect(signal.aborted).toBe(false);
    unmount();
    expect(signal.aborted).toBe(true);
  });

  it("warns before leaving with unsaved edits, and not otherwise", async () => {
    render(<OfferEditor offer={saved} />);
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(false);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(leave()).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(leave()).toBe(false);
  });

  it("shows the reasons of a validation 422", async () => {
    patch.mockResolvedValue({
      error: {
        detail: [
          { loc: ["body", "edits", "2", "cpm_eur"], msg: "Input should be less than or equal to 1000", type: "x" },
          { loc: ["body", "edits", "3", "fee_eur"], msg: "Input should be greater than 0", type: "x" },
        ],
      },
      response: new Response(null, { status: 422 }),
    });
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Not saved: cpm_eur: Input should be less than or equal to 1000; fee_eur: Input should be greater than 0",
    );
  });
});

describe("OfferEditor: deal terms (#131)", () => {
  const threeMonths = { ...NO_TERMS, exclusivity: "3_months" as const };

  it("a term reprices every included creator and the total without a request", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<OfferEditor offer={runOffer} />);
    await userEvent.click(screen.getByRole("button", { name: "3 months × 1.3" }));
    // (8200 + 4500 + 16800 + 2400) × 1.3
    expect(total().getByText("€41,470.00")).toBeInTheDocument();
    expect(total().getByText("1 unsaved change")).toBeInTheDocument();
    const tudor = screen.getByRole("article", { name: "Tudor Pavel (mock)" });
    expect(within(tudor).getByText("€10,660.00")).toBeInTheDocument();
    expect(within(tudor).getByText("× 1.3 exclusivity, 3 months")).toBeInTheDocument();
    // A Bench price carries the term: Sorina's €15,000 × 1.3.
    expect(region(/Bench/).getByText("€19,500.00")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(patch).not.toHaveBeenCalled();
  });

  it("Save sends the terms with the edits, then shows the backend's total", async () => {
    patch.mockResolvedValue(ok({ ...runOffer, terms: threeMonths, current_total: 41470 }));
    render(<OfferEditor offer={runOffer} />);
    await userEvent.click(screen.getByRole("button", { name: "3 months × 1.3" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(total().getByText("All changes saved")).toBeInTheDocument());
    expect(patch.mock.calls[0]?.[1].body).toEqual({ edits: {}, terms: threeMonths });
    expect(total().getByText("€41,470.00")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "3 months × 1.3" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a saved term loads set, and Discard returns to it", async () => {
    render(<OfferEditor offer={{ ...runOffer, terms: threeMonths, current_total: 41470 }} />);
    expect(screen.getByRole("button", { name: "3 months × 1.3" })).toHaveAttribute("aria-pressed", "true");
    expect(total().getByText("€41,470.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "None" }));
    expect(total().getByText("€31,900.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(total().getByText("€41,470.00")).toBeInTheDocument();
    expect(total().getByText("All changes saved")).toBeInTheDocument();
  });
});

describe("OfferEditor: the client's answer and the Won lock (#131)", () => {
  const accepted = {
    kind: "accepted" as const,
    name: "Maria Enache",
    note: "Please start in January.",
    tier: "tier1" as const,
    total_eur: 29500,
    declined_slot_ids: [],
    at: "2026-12-12T13:20:00Z",
  };
  const won: Offer = { ...saved, status: "won", answer: accepted };

  it("a Won deal shows the accept and renders every control disabled, with no Save", () => {
    render(<OfferEditor offer={won} />);
    const banner = screen.getByRole("region", { name: "Client answer" });
    expect(banner).toHaveTextContent("Accepted by Maria Enache");
    expect(banner).toHaveTextContent("Creators only · €29,500.00");
    expect(banner).toHaveTextContent(
      "This deal is locked while it is Won. Set the status back to Sent or Draft to change it.",
    );
    for (const s of screen.getAllByRole("switch")) expect(s).toBeDisabled();
    expect(screen.queryAllByRole("slider")).toHaveLength(0); // a Won CPM is shown, not a slider
    for (const fee of screen.queryAllByRole("spinbutton")) expect(fee).toBeDisabled();
    for (const add of region(/Bench/).getAllByRole("button", { name: /^Add / })) expect(add).toBeDisabled();
    for (const step of screen.queryAllByRole("button", { name: /^One (more|less) / })) expect(step).toBeDisabled();
    expect(screen.queryByRole("combobox", { name: "Add a deliverable" })).toBeNull();
    const terms = region(/Deal terms/);
    for (const b of terms.getAllByRole("button")) expect(b).toBeDisabled();
    for (const c of terms.getAllByRole("checkbox")) expect(c).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Back to the run's offer" })).toBeNull();
  });

  it("a Won deal set by the rep shows only the lock sentence", () => {
    render(<OfferEditor offer={{ ...saved, status: "won", answer: null }} />);
    expect(screen.queryByRole("region", { name: "Client answer" })).toBeNull();
    expect(
      screen.getByText("This deal is locked while it is Won. Set the status back to Sent or Draft to change it."),
    ).toBeInTheDocument();
    expect(switchFor("Tudor Pavel (mock)")).toBeDisabled();
  });

  it("a change request shows its note and leaves the deal editable", async () => {
    const changes = { ...accepted, kind: "changes" as const, tier: null, total_eur: null, note: "Swap the Short.", declined_slot_ids: [] };
    render(<OfferEditor offer={{ ...saved, answer: changes }} />);
    const banner = screen.getByRole("region", { name: "Client answer" });
    expect(banner).toHaveTextContent("The client asked for changes");
    expect(banner).toHaveTextContent("“Swap the Short.”");
    expect(screen.queryByText(/This deal is locked/)).toBeNull();
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("setting the status back to Sent unlocks the deal and drops the accept", async () => {
    patch.mockResolvedValue(ok({ ...won, status: "sent", answer: null }));
    render(<OfferEditor offer={won} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Status" }), "sent");
    await waitFor(() => expect(switchFor("Tudor Pavel (mock)")).toBeEnabled());
    expect(screen.queryByRole("region", { name: "Client answer" })).toBeNull();
    expect(screen.queryByText(/This deal is locked/)).toBeNull();
  });

  it("has no Results section before Won, and opens it once the deal is Won (#131 Part C)", () => {
    const { rerender } = render(<OfferEditor offer={saved} />);
    expect(screen.queryByRole("region", { name: "Results" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: "Landing page" })).toBeNull();
    rerender(<OfferEditor offer={{ ...saved, status: "draft" }} />);
    expect(screen.queryByRole("region", { name: "Results" })).toBeNull();
    rerender(<OfferEditor offer={won} />);
    const results = region(/^Results$/);
    expect(results.getByRole("textbox", { name: "Landing page" })).toBeEnabled();
    for (const entry of saved.tracking) expect(results.getByText(entry.code)).toBeInTheDocument();
  });

  it("links to the contract draft", () => {
    render(<OfferEditor offer={{ ...saved, id: 40 }} />);
    expect(screen.getByRole("link", { name: "Contract draft" })).toHaveAttribute("href", "/contract/40");
  });
});

describe("OfferEditor: funnel roles (#131)", () => {
  /** Chips on the page that are marked as serving the brief. */
  const servingChips = () => document.querySelectorAll('[data-role][data-serves="true"]');

  it("marks the lines that serve the brief's stage and the count matches, Tier 1 and Tier 2", async () => {
    render(<OfferEditor offer={saved} />);
    expect(total().getByText("1 of 3 lines serve awareness")).toBeInTheDocument();
    expect(servingChips()).toHaveLength(1);
    const inOffer = region(/In the offer/);
    expect(inOffer.getByText("Awareness · serves the brief")).toBeInTheDocument();
    expect(inOffer.getAllByText("Consideration")).toHaveLength(2);
    // The Bench shows the role plain: a Bench creator is not a line of the offer.
    const bench = region(/Bench/);
    expect(bench.getByText("Awareness")).toBeInTheDocument();
    expect(bench.getByText("Consideration")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("radio", { name: "Tier 2" }));
    expect(total().getByText("2 of 5 lines serve awareness")).toBeInTheDocument();
    expect(servingChips()).toHaveLength(2);
    expect(region(/Vault slots/).getByText("Consideration")).toBeInTheDocument();
    expect(region(/Owned events/).getByText("Awareness · serves the brief")).toBeInTheDocument();
  });

  it("recounts when a creator is switched off", async () => {
    render(<OfferEditor offer={saved} />);
    await userEvent.click(switchFor("Mara Stan (mock)"));
    expect(total().getByText("0 of 2 lines serve awareness")).toBeInTheDocument();
    expect(servingChips()).toHaveLength(0);
  });

  it("an offer with no stage shows the chips, Not set and no count line", () => {
    const none = { ...saved, parsed_brief: { ...saved.parsed_brief, objective_stage: null } };
    render(<OfferEditor offer={none} />);
    expect(region(/In the offer/).getByText("Awareness")).toBeInTheDocument();
    expect(servingChips()).toHaveLength(0);
    expect(total().queryByText(/lines? serves?/)).toBeNull();
    expect(screen.getByRole("region", { name: "The brief" })).toHaveTextContent("StageNot set");
  });
});
