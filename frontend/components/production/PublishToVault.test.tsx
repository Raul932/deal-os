import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { PublishToVault } from "./PublishToVault";
import { SlotRequestsProvider, useReportSlotBusy } from "./SlotRequests";

function SavingSlot({ busy }: { busy: boolean }) {
  useReportSlotBusy(7, busy);
  return null;
}

afterEach(() => vi.clearAllMocks());

const published = (ids: number[]) =>
  Promise.resolve({ data: { published_slot_ids: ids }, response: new Response(null, { status: 200 }) });
const openButton = () => screen.getByRole("button", { name: "Publish to Vault" });
const confirm = () => screen.getByRole("button", { name: /^Publish$|Publishing/ });

describe("PublishToVault", () => {
  it("is disabled with a reason when no slot is approved", () => {
    render(<PublishToVault productionId={1} approved={0} />);
    expect(openButton()).toBeDisabled();
    expect(screen.getByText("Approve a slot to publish it")).toBeInTheDocument();
  });

  it("asks for confirmation and sends nothing on Cancel", async () => {
    render(<PublishToVault productionId={1} approved={2} />);
    await userEvent.click(openButton());
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Publish to the Vault?");
    expect(dialog).toHaveTextContent("Publish 2 approved slots to the Inventory Vault.");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(post).not.toHaveBeenCalled();
  });

  it("publishes on confirm, reports the count and refreshes", async () => {
    post.mockImplementation(() => published([3, 8]));
    render(<PublishToVault productionId={1} approved={2} />);
    await userEvent.click(openButton());
    await userEvent.click(confirm());
    expect(post).toHaveBeenCalledWith("/api/productions/{production_id}/publish", {
      params: { path: { production_id: 1 } },
    });
    expect(await screen.findByText("Published 2 slots")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View in the Vault" })).toHaveAttribute("href", "/vault");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("says nothing new when the backend publishes no slots", async () => {
    post.mockImplementation(() => published([]));
    render(<PublishToVault productionId={1} approved={1} />);
    await userEvent.click(openButton());
    await userEvent.click(confirm());
    expect(await screen.findByText("Nothing new to publish")).toBeInTheDocument();
  });

  it("shows the error in the dialog and keeps it open when publishing fails", async () => {
    post.mockResolvedValue({ error: { detail: "Production not found" }, response: new Response(null, { status: 409 }) });
    render(<PublishToVault productionId={1} approved={1} />);
    await userEvent.click(openButton());
    await userEvent.click(confirm());
    const dialog = screen.getByRole("dialog");
    expect(await screen.findByRole("alert")).toHaveTextContent("Production not found");
    expect(dialog).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("is disabled while a slot request is pending and enabled once it settles", async () => {
    const view = (busy: boolean) => (
      <SlotRequestsProvider>
        <SavingSlot busy={busy} />
        <PublishToVault productionId={1} approved={2} />
      </SlotRequestsProvider>
    );
    const { rerender } = render(view(true));
    expect(openButton()).toBeDisabled();
    rerender(view(false));
    expect(openButton()).toBeEnabled();
    expect(post).not.toHaveBeenCalled();
  });

  it("shows only the result, not the approve hint, once the approved slots are published", async () => {
    post.mockImplementation(() => published([3, 8]));
    const { rerender } = render(<PublishToVault productionId={1} approved={2} />);
    await userEvent.click(openButton());
    await userEvent.click(confirm());
    expect(await screen.findByText("Published 2 slots")).toBeInTheDocument();
    rerender(<PublishToVault productionId={1} approved={0} />);
    expect(screen.getByText("Published 2 slots")).toBeInTheDocument();
    expect(screen.queryByText("Approve a slot to publish it")).not.toBeInTheDocument();
  });

  it("publishes once on a double click of Publish", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<PublishToVault productionId={1} approved={1} />);
    await userEvent.click(openButton());
    await userEvent.dblClick(confirm());
    expect(post).toHaveBeenCalledTimes(1);
  });
});
