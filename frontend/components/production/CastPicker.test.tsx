import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import creators from "../../../contracts/mocks/creators.json";
import type { CreatorSummary } from "@/lib/creators";
import { CastPicker, fold } from "./CastPicker";

const roster: CreatorSummary[] = [
  { ...(creators[0] as CreatorSummary), id: 1, name: "Theo Zeciu", median_views_10: 129937 },
  { ...(creators[0] as CreatorSummary), id: 2, name: "Sélly", median_views_10: 900000 },
  { ...(creators[0] as CreatorSummary), id: 3, name: "Mara Stan", median_views_10: null },
];

function renderPicker(value: number | null = null, onPick = vi.fn()) {
  render(<CastPicker label="Choose who plays ANDA" roster={roster} value={value} onPick={onPick} />);
  return onPick;
}

const options = () => screen.getAllByRole("option").map((o) => o.textContent);

describe("CastPicker", () => {
  it("shows the label until a creator is picked", () => {
    renderPicker();
    expect(screen.getByRole("button", { name: "Choose who plays ANDA" })).toHaveAttribute("aria-expanded", "false");
  });

  it("shows the picked creator", () => {
    renderPicker(1);
    expect(screen.getByRole("button", { name: /Theo Zeciu/ })).toBeInTheDocument();
  });

  it("lists the roster with median views and filters it, case and accents ignored", async () => {
    renderPicker();
    await userEvent.click(screen.getByRole("button", { name: "Choose who plays ANDA" }));
    expect(screen.getByRole("combobox", { name: "Search the roster" })).toHaveFocus();
    expect(options()).toEqual([
      expect.stringContaining("Theo Zeciu"),
      expect.stringContaining("Sélly"),
      expect.stringContaining("Mara Stan"),
    ]);
    expect(options()[0]).toContain("129.9K median views");
    await userEvent.type(screen.getByRole("combobox"), "SELLY");
    expect(options()).toEqual([expect.stringContaining("Sélly")]);
  });

  it("picks with a click", async () => {
    const onPick = renderPicker();
    await userEvent.click(screen.getByRole("button", { name: "Choose who plays ANDA" }));
    await userEvent.click(screen.getByRole("option", { name: /Mara Stan/ }));
    expect(onPick).toHaveBeenCalledWith(3);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("is keyboard-operable: arrows move, Enter picks", async () => {
    const onPick = renderPicker();
    await userEvent.click(screen.getByRole("button", { name: "Choose who plays ANDA" }));
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}{Enter}");
    expect(onPick).toHaveBeenCalledWith(2);
  });

  it("Escape closes and returns focus to the button", async () => {
    const onPick = renderPicker();
    const button = screen.getByRole("button", { name: "Choose who plays ANDA" });
    await userEvent.click(button);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(button).toHaveFocus();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("offers Remove from cast when a creator is set", async () => {
    const onPick = renderPicker(1);
    await userEvent.click(screen.getByRole("button", { name: /Theo Zeciu/ }));
    await userEvent.click(screen.getByRole("option", { name: "Remove from cast" }));
    expect(onPick).toHaveBeenCalledWith(null);
  });

  it("picking the creator already set changes nothing", async () => {
    const onPick = renderPicker(1);
    await userEvent.click(screen.getByRole("button", { name: /Theo Zeciu/ }));
    await userEvent.click(screen.getByRole("option", { name: /Theo Zeciu/ }));
    expect(onPick).not.toHaveBeenCalled();
  });
});

describe("fold", () => {
  it("drops case and accents", () => {
    expect(fold("Ștefan Bănică")).toBe("stefan banica");
  });
});
