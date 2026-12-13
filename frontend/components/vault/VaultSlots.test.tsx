import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultLayout, VaultOverview } from "@/lib/vault";

import { VaultSlots } from "./VaultSlots";

const { slots } = raw as VaultOverview;

function setup(layout: VaultLayout, list = slots, selectedId: number | null = null) {
  const onSelect = vi.fn();
  const onClear = vi.fn();
  render(<VaultSlots slots={list} layout={layout} selectedId={selectedId} onSelect={onSelect} onClear={onClear} />);
  return { onSelect, onClear };
}

const slotButtons = () => screen.getAllByRole("button").filter((b) => /Scene \d/.test(b.textContent ?? ""));

describe("VaultSlots", () => {
  it.each<VaultLayout>(["cards", "list"])("marks a flagged slot as unsafe, and only that one (%s)", (layout) => {
    const flagged = slots.map((s, i) => (i === 0 ? { ...s, safety_flag: true, safety_reason: "Shows a minor" } : s));
    setup(layout, flagged);
    expect(screen.getAllByText("Flagged unsafe")).toHaveLength(1);
    expect(screen.getByText("Flagged unsafe")).toHaveAttribute("title", "Shows a minor");
  });

  it.each<VaultLayout>(["cards", "list"])("renders one button per slot, grouped by production (%s)", (layout) => {
    setup(layout);
    expect(slotButtons()).toHaveLength(slots.length);
    const selly = screen.getByRole("region", { name: "Selly Show S2" });
    expect(within(selly).getByText("YouTube show")).toBeInTheDocument();
    expect(within(selly).getByText("2 slots")).toBeInTheDocument();
  });

  it.each<VaultLayout>(["cards", "list"])("shows the reserved slot's status and holders (%s)", (layout) => {
    setup(layout);
    const reserved = slotButtons().find((b) => b.textContent?.includes("Coffee"))!;
    expect(within(reserved).getByText("Reserved")).toBeInTheDocument();
    expect(within(reserved).getByText("Jacobs, Nescafé")).toBeInTheDocument();
    expect(within(reserved).getByText("€15,000")).toBeInTheDocument();
  });

  it("shows the card's picture the server chose, with its label", () => {
    const [first, ...rest] = slots;
    const glovo = { ...first!, image_url: "http://x/glovo.png", image_brand: "Glovo", image_kind: "buyer" as const, image_pending: false };
    setup("cards", [glovo, ...rest]);
    expect(screen.getByRole("img", { name: "Glovo concept preview" })).toHaveAttribute("src", "http://x/glovo.png");
    expect(screen.getByText("Concept preview · Glovo")).toBeInTheDocument();
  });

  it("labels a suggested brand's preview as a suggestion, not a deal", () => {
    const [first, ...rest] = slots;
    const glovo = { ...first!, image_url: "http://x/glovo.png", image_brand: "Glovo", image_kind: "suggested" as const, image_pending: false };
    setup("cards", [glovo, ...rest]);
    expect(screen.getByText("Concept preview · suggested for Glovo")).toBeInTheDocument();
    expect(screen.queryByText("Concept preview · Glovo")).not.toBeInTheDocument();
  });

  it("labels an unbranded still as Scene still", () => {
    const [first, ...rest] = slots;
    const still = { ...first!, image_url: "http://x/still.png", image_brand: null, image_pending: false };
    setup("cards", [still, ...rest]);
    expect(screen.getByRole("img", { name: "Scene still" })).toBeInTheDocument();
    expect(screen.getByText("Scene still", { selector: "span" })).toBeInTheDocument();
  });

  it("says Making preview… while the picture is made, and No preview yet otherwise", () => {
    const list = slots.map((s, i) => ({ ...s, image_url: null, image_brand: null, image_pending: i === 0 }));
    setup("cards", list);
    expect(screen.getAllByText("Making preview…")).toHaveLength(1);
    expect(screen.getAllByText("No preview yet")).toHaveLength(slots.length - 1);
    expect(screen.queryAllByRole("img")).toHaveLength(0);
  });

  it("shows no picture from previews alone: the server decides", () => {
    const list = slots.map((s) => ({ ...s, image_url: null, image_brand: null, image_pending: false }));
    expect(list.some((s) => s.previews.length > 0)).toBe(true);
    setup("cards", list);
    expect(screen.queryAllByRole("img")).toHaveLength(0);
    expect(screen.getAllByText("No preview yet")).toHaveLength(slots.length);
  });

  it("marks the selected slot and selects a clicked one", async () => {
    const { onSelect } = setup("list", slots, 7);
    const [first, second] = slotButtons();
    expect(first).toHaveAttribute("aria-current", "true");
    expect(second).not.toHaveAttribute("aria-current");
    await userEvent.click(second!);
    expect(onSelect).toHaveBeenCalledWith(8);
  });

  it("says no slot matches and offers to clear the filters", async () => {
    const { onClear } = setup("cards", []);
    expect(screen.getByText(/No slot matches\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear the filters" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});
