import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import { LAYOUT_KEY, type VaultOverview } from "@/lib/vault";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: vi.fn(), PATCH: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { VaultBoard } from "./VaultBoard";

const overview = raw as VaultOverview;
const slotButtons = () => screen.getAllByRole("button").filter((b) => /Scene \d/.test(b.textContent ?? ""));
const panel = () => screen.getByRole("region", { name: /·/ });

beforeEach(() => window.localStorage.clear());

describe("VaultBoard", () => {
  it("opens in Cards with the first slot in the panel", () => {
    render(<VaultBoard overview={overview} />);
    expect(screen.getByRole("button", { name: "Cards" })).toHaveAttribute("aria-pressed", "true");
    expect(slotButtons()).toHaveLength(4);
    expect(slotButtons()[0]).toHaveAttribute("aria-current", "true");
    expect(within(panel()).getByRole("heading", { level: 2 })).toHaveTextContent("Soft drinks · Prop");
  });

  it("leaves only the sold slot when Sold is pressed, and every slot when pressed again", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(screen.getByRole("button", { name: /^Sold/ }));
    expect(slotButtons()).toHaveLength(1);
    expect(slotButtons()[0]).toHaveTextContent("Telecom");
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Sold/ }));
    expect(slotButtons()).toHaveLength(4);
  });

  it("says no slot matches a query and clears it", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search the Vault" }), "zzz");
    expect(screen.getByText(/No slot matches\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear the filters" }));
    expect(slotButtons()).toHaveLength(4);
    expect(screen.getByRole("searchbox", { name: "Search the Vault" })).toHaveValue("");
  });

  it("stores List under vault-view and shows the same slots", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(screen.getByRole("button", { name: "List" }));
    expect(window.localStorage.getItem(LAYOUT_KEY)).toBe("list");
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
    expect(slotButtons()).toHaveLength(4);
    expect(screen.queryByText("No preview yet")).toBeNull();
  });

  it("opens in the stored layout", () => {
    window.localStorage.setItem(LAYOUT_KEY, "list");
    render(<VaultBoard overview={overview} />);
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows a clicked slot in the panel", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(slotButtons().find((b) => b.textContent?.includes("Coffee"))!);
    expect(within(panel()).getByRole("heading", { level: 2 })).toHaveTextContent("Coffee · Prop");
    expect(within(panel()).getByText("Reserved by 2 deals")).toBeInTheDocument();
  });

  it("asks to pick a slot when the selected one is gone after a refresh", () => {
    const { rerender } = render(<VaultBoard overview={overview} />);
    rerender(<VaultBoard overview={{ ...overview, slots: overview.slots.slice(1) }} />);
    expect(
      screen.getByText("Pick a slot to see why it is worth its price and where it is being sold."),
    ).toBeInTheDocument();
  });
});
