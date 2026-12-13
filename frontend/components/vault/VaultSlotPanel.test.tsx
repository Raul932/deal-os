import { Activity } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

// The preview's product-image check never answers unless a test says otherwise.
const get = vi.fn<(...args: unknown[]) => Promise<unknown>>(() => new Promise(() => {}));
const post = vi.fn();
const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PATCH: (...args: unknown[]) => patch(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { VaultSlotPanel } from "./VaultSlotPanel";

const { slots } = raw as VaultOverview;
const byId = (id: number) => slots.find((s) => s.id === id)!;
const available = byId(7);
const reserved = byId(11);
const sold = byId(12);

const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
const conflict = (detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status: 409 }) });

const refused = (detail: unknown) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status: 422 }) });

afterEach(() => vi.clearAllMocks());

describe("VaultSlotPanel", () => {
  it("lists a reserved slot's deals with links and blocks price and take-out", () => {
    render(<VaultSlotPanel slot={reserved} />);
    expect(screen.getByText("Reserved by 2 deals")).toBeInTheDocument();
    const deals = within(screen.getByRole("list", { name: "Deals that list this slot" })).getAllByRole("listitem");
    expect(deals).toHaveLength(2);
    expect(within(deals[0]!).getByRole("link", { name: "Deal #41" })).toHaveAttribute("href", "/offers/41");
    expect(within(deals[1]!).getByRole("link", { name: "Deal #38" })).toHaveAttribute("href", "/offers/38");
    expect(within(deals[0]!).getByText("Sent")).toBeInTheDocument();
    expect(screen.getByText("The first deal marked Won gets the slot.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change price" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Take out of the Vault" })).toBeDisabled();
    expect(screen.getByText("Release it first to change its price or take it out.")).toBeInTheDocument();
  });

  it("says a sold slot is closed and offers Release only on the holding deal", () => {
    render(<VaultSlotPanel slot={sold} />);
    expect(screen.getByText("Sold to Vodafone")).toBeInTheDocument();
    expect(screen.getByText("A sold slot is closed.")).toBeInTheDocument();
    const release = screen.getAllByRole("button", { name: /^Release/ });
    expect(release).toHaveLength(1);
    expect(release[0]).toHaveAccessibleName("Release the slot from Vodafone, deal #36");
  });

  it("releases one deal, then refreshes and confirms", async () => {
    post.mockImplementation(() => ok({ ...reserved }));
    render(<VaultSlotPanel slot={reserved} />);
    await userEvent.click(screen.getByRole("button", { name: /Release the slot from Jacobs/ }));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/vault/slots/{slot_id}/release", {
      params: { path: { slot_id: 11 } },
      body: { offer_id: 41 },
      signal: expect.any(AbortSignal),
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Released. Deal #41 keeps its status.");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("shows the backend's error when a release fails", async () => {
    post.mockImplementation(() => conflict("That deal does not hold this slot"));
    render(<VaultSlotPanel slot={reserved} />);
    await userEvent.click(screen.getByRole("button", { name: /Release the slot from Nescaf/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That deal does not hold this slot");
    expect(screen.queryByRole("status")).toBeNull();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("shows why the slot is worth it: fit, reason, lines, brands, evidence and the rewrite", () => {
    render(<VaultSlotPanel slot={available} />);
    expect(screen.getByText("Fit 9/10")).toBeInTheDocument();
    expect(screen.getByText("The scene already shows soft drinks on screen")).toBeInTheDocument();
    expect(screen.getByLabelText("Script lines")).toHaveTextContent("Petrecere pe plajă: băuturi răcoritoare.");
    expect(within(screen.getByRole("list", { name: "Suggested brands" })).getByText("Coca-Cola")).toBeInTheDocument();
    expect(screen.getByText("Blocked: Pepsi")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Evidence" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Before / After" })).toBeInTheDocument();
    expect(screen.getByText("Not in a deal yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Script-to-Sponsors" })).toHaveAttribute(
      "href",
      "/script-to-sponsors/1",
    );
  });

  it("saves a new price and refreshes", async () => {
    patch.mockImplementation(() => ok({ ...available, value_eur: 6100 }));
    render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    const input = screen.getByLabelText("New price");
    await userEvent.clear(input);
    await userEvent.type(input, "6100");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(patch).toHaveBeenCalledWith("/api/vault/slots/{slot_id}", {
      params: { path: { slot_id: 7 } },
      body: { value_eur: 6100 },
      signal: expect.any(AbortSignal),
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Price saved. Saved deals keep the price they were built with.",
    );
    expect(screen.queryByLabelText("New price")).toBeNull();
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends nothing for an empty price", async () => {
    render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    await userEvent.clear(screen.getByLabelText("New price"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(patch).not.toHaveBeenCalled();
    expect(screen.getByText(/Enter a price above/)).toBeInTheDocument();
  });

  it("takes the slot out only after confirmation", async () => {
    const onTakenOut = vi.fn();
    patch.mockImplementation(() => ok({ ...available, status: "approved" }));
    render(<VaultSlotPanel slot={available} onTakenOut={onTakenOut} />);
    await userEvent.click(screen.getByRole("button", { name: "Take out of the Vault" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Take this slot out of the Vault?");
    expect(dialog).toHaveTextContent("It goes back to Approved in Weekend la mare.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(patch).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Take out of the Vault" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Take out" }));
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith("/api/vault/slots/{slot_id}", {
      params: { path: { slot_id: 7 } },
      body: { published: false },
      signal: expect.any(AbortSignal),
    });
    expect(onTakenOut).toHaveBeenCalledWith("Taken out. The slot is Approved again in Weekend la mare.");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("flags an unsafe scene with its reason in the header", () => {
    const flagged = { ...available, safety_flag: true, safety_reason: "Scene 4 shows a minor" };
    render(<VaultSlotPanel slot={flagged} />);
    expect(screen.getByText("Unsafe scene: Scene 4 shows a minor")).toBeInTheDocument();
  });

  it("shows no flag on a safe slot", () => {
    render(<VaultSlotPanel slot={available} />);
    expect(screen.queryByText(/Unsafe scene/)).toBeNull();
  });

  it("refuses a price above the limit at the field, without calling the backend", async () => {
    render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    const input = screen.getByLabelText("New price");
    await userEvent.clear(input);
    await userEvent.type(input, "1000000.01");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(patch).not.toHaveBeenCalled();
    expect(screen.getByText("The price must be above €0 and at most €1,000,000.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("refuses a price that is not a finite number", async () => {
    render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    const input = screen.getByLabelText("New price");
    await userEvent.clear(input);
    await userEvent.click(input);
    await userEvent.paste("9".repeat(400));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(patch).not.toHaveBeenCalled();
    expect(screen.getByText("The price must be above €0 and at most €1,000,000.")).toBeInTheDocument();
  });

  it("shows a 422 on the price at the price field, in readable words", async () => {
    patch.mockImplementation(() =>
      refused([{ loc: ["body", "value_eur"], msg: "Input should be greater than 0", type: "greater_than" }]),
    );
    render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("The price must be above €0 and at most €1,000,000.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByLabelText("New price")).toHaveAttribute("aria-invalid", "true");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("aborts a request in flight when it unmounts", async () => {
    patch.mockImplementation(() => new Promise(() => {}));
    const { unmount } = render(<VaultSlotPanel slot={available} />);
    await userEvent.click(screen.getByRole("button", { name: "Change price" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const signal = patch.mock.calls[0]![1].signal as AbortSignal;
    expect(signal.aborted).toBe(false);
    unmount();
    expect(signal.aborted).toBe(true);
  });

  it("drops a pending take-out, its dialog and its notice when hidden and shown again", async () => {
    let resolve: (v: unknown) => void = () => {};
    patch.mockImplementation(() => new Promise((r) => (resolve = r)));
    const tree = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <VaultSlotPanel slot={available} />
      </Activity>
    );
    const { rerender } = render(tree("visible"));
    await userEvent.click(screen.getByRole("button", { name: "Take out of the Vault" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Take out" }));
    const signal = patch.mock.calls[0]![1].signal as AbortSignal;
    rerender(tree("hidden"));
    expect(signal.aborted).toBe(true);
    resolve({ data: { ...available }, response: new Response(null, { status: 200 }) });
    await Promise.resolve();
    rerender(tree("visible"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(refresh).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Take out of the Vault" })).toBeEnabled();
  });

  it("sends one request on a double click of Release", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<VaultSlotPanel slot={reserved} />);
    await userEvent.dblClick(screen.getByRole("button", { name: /Release the slot from Jacobs/ }));
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("shows the concept preview with the brands it is given, open on the slot's preview", () => {
    render(<VaultSlotPanel slot={available} brands={["Coca-Cola", "Fanta"]} />);
    const preview = screen.getByRole("region", { name: "Concept preview" });
    const brand = within(preview).getByRole("combobox", { name: "Brand for the preview" });
    // The slot's Pepsi hero preview adds Pepsi to the list and is shown.
    expect(within(brand).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Coca-Cola",
      "Fanta",
      "Pepsi",
      "Other brand…",
    ]);
    expect(brand).toHaveValue("Pepsi");
    expect(within(preview).getByRole("button", { name: "Hero" })).toHaveAttribute("aria-pressed", "true");
    expect(within(preview).getByRole("img", { name: "Pepsi hero concept preview" })).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });
});

describe("Start an offer with it (#142)", () => {
  const foodSlot = byId(8);

  it("links to the Deal Room with the chosen brand and the slot's category", async () => {
    render(<VaultSlotPanel slot={foodSlot} brands={["Bolt Food", "Tazz"]} />);
    const start = screen.getByRole("link", { name: "Start an offer with it" });
    expect(start).toHaveAttribute("href", "/deal-room?brand=Bolt%20Food&category=food_delivery");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Brand for the offer" }), "Tazz");
    expect(start).toHaveAttribute("href", "/deal-room?brand=Tazz&category=food_delivery");
  });

  it.each([
    ["a reserved slot", () => reserved, "Reserved by another deal: it joins an offer only once released."],
    ["a sold slot", () => sold, "Already sold: an offer cannot include it."],
    ["an unsafe slot", () => ({ ...foodSlot, safety_flag: true }), "Flagged unsafe: an offer leaves it out."],
    [
      "a slot not yet available",
      () => ({ ...foodSlot, available_from: "2999-01-01" }),
      "Not available until 2999-01-01.",
    ],
    [
      "a slot whose availability ended",
      () => ({ ...foodSlot, available_to: "2000-01-01" }),
      "Availability ended on 2000-01-01.",
    ],
  ])("is disabled, with its reason, on %s", (_name, make, reason) => {
    render(<VaultSlotPanel slot={make()} brands={["Orange"]} />);
    expect(screen.queryByRole("link", { name: "Start an offer with it" })).not.toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Start an offer with it" });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(reason);
    expect(screen.getByRole("combobox", { name: "Brand for the offer" })).toBeDisabled();
  });

  it("is a link on a published, safe slot inside its dates", () => {
    render(<VaultSlotPanel slot={{ ...foodSlot, available_from: "2000-01-01", available_to: "2999-01-01" }} brands={["Tazz"]} />);
    expect(screen.getByRole("link", { name: "Start an offer with it" })).toHaveAttribute(
      "href",
      "/deal-room?brand=Tazz&category=food_delivery",
    );
  });

  it("opens the category alone when the slot has no brand to offer", () => {
    render(<VaultSlotPanel slot={foodSlot} />);
    expect(screen.queryByRole("combobox", { name: "Brand for the offer" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start an offer with it" })).toHaveAttribute(
      "href",
      "/deal-room?category=food_delivery",
    );
  });
});
