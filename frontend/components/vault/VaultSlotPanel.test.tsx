import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

const post = vi.fn();
const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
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
    });
    expect(onTakenOut).toHaveBeenCalledWith("Taken out. The slot is Approved again in Weekend la mare.");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends one request on a double click of Release", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<VaultSlotPanel slot={reserved} />);
    await userEvent.dblClick(screen.getByRole("button", { name: /Release the slot from Jacobs/ }));
    expect(post).toHaveBeenCalledTimes(1);
  });
});
