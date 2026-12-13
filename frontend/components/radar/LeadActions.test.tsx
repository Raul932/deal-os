import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { LeadActions } from "./LeadActions";

afterEach(() => vi.clearAllMocks());

const noContent = () => ({ response: new Response(null, { status: 204 }) });
const IDS = [627, 629, 632, 634];

function renderActions() {
  render(<LeadActions brand="Tasi Home Studio" ids={IDS} />);
}

describe("LeadActions", () => {
  it("confirms every item with the typed note, then refreshes", async () => {
    post.mockResolvedValue(noContent());
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Confirm Tasi Home Studio as paid" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Adds 4 items to the ledger as paid ads by Tasi Home Studio");
    await userEvent.type(screen.getByLabelText("Note (optional)"), "Link sticker to the shop");
    await userEvent.click(screen.getByRole("button", { name: "Confirm as paid" }));
    expect(post).toHaveBeenCalledWith("/api/radar/leads/confirm", {
      body: { content_item_ids: IDS, note: "Link sticker to the shop" },
    });
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("sends no note when the field is blank", async () => {
    post.mockResolvedValue(noContent());
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Confirm Tasi Home Studio as paid" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm as paid" }));
    expect(post.mock.calls[0]![1]).toEqual({ body: { content_item_ids: IDS, note: null } });
  });

  it("says one item for a single post", async () => {
    render(<LeadActions brand="Metapic" ids={[4198]} />);
    await userEvent.click(screen.getByRole("button", { name: "Confirm Metapic as paid" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Adds 1 item to the ledger");
  });

  it("dismisses every item and refreshes", async () => {
    post.mockResolvedValue(noContent());
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    await userEvent.click(screen.getByRole("button", { name: "Dismiss lead" }));
    expect(post).toHaveBeenCalledWith("/api/radar/leads/dismiss", { body: { content_item_ids: IDS } });
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("asks before dismissing and sends nothing until it is confirmed", async () => {
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Dismiss this lead? It won't show again.");
    expect(screen.getByRole("button", { name: "Dismiss lead" })).toHaveClass("min-h-11");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveClass("min-h-11");
    expect(post).not.toHaveBeenCalled();
  });

  it("cancels the dismissal with the Cancel button or Escape", async () => {
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("sends one dismiss request on a double click", async () => {
    post.mockReturnValue(new Promise(() => {}));
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    const button = screen.getByRole("button", { name: "Dismiss lead" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("keeps the buttons off after success, until the lead is gone", async () => {
    post.mockResolvedValue(noContent());
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    await userEvent.click(screen.getByRole("button", { name: "Dismiss lead" }));
    expect(refresh).toHaveBeenCalledTimes(1);
    // The refresh has not removed the card yet: no second action may fire.
    expect(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Confirm Tasi Home Studio as paid" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("sends one confirm request on a double click", async () => {
    post.mockReturnValue(new Promise(() => {}));
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Confirm Tasi Home Studio as paid" }));
    const confirm = screen.getByRole("button", { name: "Confirm as paid" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("shows an error and keeps the lead when dismiss fails", async () => {
    post.mockResolvedValue({ error: { detail: "Lead not found" }, response: new Response(null, { status: 404 }) });
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Tasi Home Studio" }));
    await userEvent.click(screen.getByRole("button", { name: "Dismiss lead" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("keeps the dialog open with the error when confirm fails", async () => {
    post.mockResolvedValue({ error: { detail: "Lead not found" }, response: new Response(null, { status: 404 }) });
    renderActions();
    await userEvent.click(screen.getByRole("button", { name: "Confirm Tasi Home Studio as paid" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm as paid" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("gives both buttons a 44 px target", () => {
    renderActions();
    for (const name of ["Confirm Tasi Home Studio as paid", "Dismiss Tasi Home Studio"]) {
      expect(screen.getByRole("button", { name })).toHaveClass("min-h-11");
    }
  });
});
