import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis, Slot } from "@/lib/production";
import { PRICE_ERROR } from "@/lib/slot-review";

const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { SlotActions } from "./SlotActions";

afterEach(() => vi.clearAllMocks());

const slots = (raw as ProductionAnalysis).slots;
const byStatus = (status: Slot["status"]) => slots.find((s) => s.status === status)!;
const draft = byStatus("draft");
const approved = byStatus("approved");

const saved = (slot: Slot) => Promise.resolve({ data: slot, response: new Response(null, { status: 200 }) });
const approve = () => screen.getByRole("button", { name: "Approve" });
const reject = () => screen.getByRole("button", { name: "Reject" });
const priceInput = () => screen.getByRole("textbox", { name: "Price in euros" });

describe("SlotActions", () => {
  it("approves a draft slot and refreshes", async () => {
    let resolve!: (v: unknown) => void;
    patch.mockReturnValue(new Promise((r) => (resolve = r)));
    render(<SlotActions slot={draft} />);
    expect(approve()).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(approve());
    expect(patch).toHaveBeenCalledWith("/api/slots/{slot_id}", {
      params: { path: { slot_id: draft.id } },
      body: { status: "approved" },
    });
    expect(approve()).toHaveAttribute("aria-pressed", "true");
    resolve({ data: { ...draft, status: "approved" }, response: new Response(null, { status: 200 }) });
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  });

  it("rejects an approved slot", async () => {
    patch.mockImplementation(() => saved({ ...approved, status: "rejected" }));
    render(<SlotActions slot={approved} />);
    expect(approve()).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(reject());
    expect(patch).toHaveBeenCalledWith("/api/slots/{slot_id}", {
      params: { path: { slot_id: approved.id } },
      body: { status: "rejected" },
    });
    expect(reject()).toHaveAttribute("aria-pressed", "true");
  });

  it("sends one PATCH on a double click", async () => {
    patch.mockReturnValue(new Promise(() => {}));
    render(<SlotActions slot={draft} />);
    await userEvent.dblClick(approve());
    expect(patch).toHaveBeenCalledTimes(1);
  });

  it("rolls back the status and shows the error when the PATCH fails", async () => {
    patch.mockResolvedValue({ error: { detail: "Slot is locked" }, response: new Response(null, { status: 409 }) });
    render(<SlotActions slot={draft} />);
    await userEvent.click(approve());
    expect(await screen.findByRole("alert")).toHaveTextContent("Slot is locked");
    expect(approve()).toHaveAttribute("aria-pressed", "false");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("saves a new price on Enter", async () => {
    patch.mockImplementation(() => saved({ ...draft, value_eur: 2400.5 }));
    render(<SlotActions slot={draft} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit price" }));
    expect(priceInput()).toHaveValue(String(draft.value_eur));
    await userEvent.clear(priceInput());
    await userEvent.type(priceInput(), "2400,50{Enter}");
    expect(patch).toHaveBeenCalledWith("/api/slots/{slot_id}", {
      params: { path: { slot_id: draft.id } },
      body: { value_eur: 2400.5 },
    });
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("textbox", { name: "Price in euros" })).not.toBeInTheDocument();
  });

  it("shows the price error and sends nothing for an invalid price", async () => {
    render(<SlotActions slot={draft} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit price" }));
    await userEvent.clear(priceInput());
    await userEvent.type(priceInput(), "0{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent(PRICE_ERROR);
    expect(patch).not.toHaveBeenCalled();
  });

  it("closes the price input on Escape without sending", async () => {
    render(<SlotActions slot={draft} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit price" }));
    await userEvent.type(priceInput(), "9{Escape}");
    expect(screen.queryByRole("textbox", { name: "Price in euros" })).not.toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });

  it("keeps its state and shows a failure when the props refresh during a second request", async () => {
    patch.mockImplementationOnce(() => saved({ ...draft, status: "approved" }));
    const { rerender } = render(<SlotActions slot={draft} />);
    await userEvent.click(approve());
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    let fail!: (v: unknown) => void;
    patch.mockReturnValueOnce(new Promise((r) => (fail = r)));
    await userEvent.click(reject());
    // The refresh from the first save lands while the second PATCH is still in flight.
    rerender(<SlotActions slot={{ ...draft, status: "approved" }} />);
    expect(reject()).toBeDisabled();
    expect(reject()).toHaveAttribute("aria-pressed", "true");
    fail({ error: { detail: "Slot is locked" }, response: new Response(null, { status: 409 }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("Slot is locked");
    expect(approve()).toHaveAttribute("aria-pressed", "true");
    expect(patch).toHaveBeenCalledTimes(2);
  });

  it("takes the saved status from the props once nothing is in flight", async () => {
    patch.mockImplementation(() => saved({ ...draft, status: "approved" }));
    const { rerender } = render(<SlotActions slot={draft} />);
    expect(approve()).toHaveAttribute("aria-pressed", "false");
    rerender(<SlotActions slot={{ ...draft, status: "approved" }} />);
    expect(approve()).toHaveAttribute("aria-pressed", "true");
  });

  it("ties the price error to the price input", async () => {
    render(<SlotActions slot={draft} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit price" }));
    await userEvent.clear(priceInput());
    await userEvent.type(priceInput(), "abc{Enter}");
    expect(priceInput()).toHaveAccessibleDescription(PRICE_ERROR);
  });

  it("returns focus to Edit price when the price editor closes", async () => {
    patch.mockImplementation(() => saved({ ...draft, value_eur: 9000 }));
    render(<SlotActions slot={draft} />);
    const edit = () => screen.getByRole("button", { name: "Edit price" });
    await userEvent.click(edit());
    await userEvent.keyboard("{Escape}");
    expect(edit()).toHaveFocus();
    await userEvent.click(edit());
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(edit()).toHaveFocus();
    await userEvent.click(edit());
    await userEvent.clear(priceInput());
    await userEvent.type(priceInput(), "9000{Enter}");
    await vi.waitFor(() => expect(edit()).toHaveFocus());
  });

  it("ignores Escape while a price save is in flight and keeps focus in the editor", async () => {
    let resolve!: (value: unknown) => void;
    patch.mockImplementation(() => new Promise((r) => (resolve = r)));
    render(<SlotActions slot={draft} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit price" }));
    await userEvent.clear(priceInput());
    await userEvent.type(priceInput(), "9000{Enter}");
    await userEvent.keyboard("{Escape}");
    expect(priceInput()).toBeInTheDocument();
    resolve(await saved({ ...draft, value_eur: 9000 }));
    const edit = await screen.findByRole("button", { name: "Edit price" });
    await vi.waitFor(() => expect(edit).toHaveFocus());
  });

  it("shows only the status for a published slot", () => {
    render(<SlotActions slot={byStatus("published")} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("Published")).toBeInTheDocument();
  });
});
