import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import { NO_FILTERS, type VaultOverview } from "@/lib/vault";

import { VaultFilters } from "./VaultFilters";

const { slots } = raw as VaultOverview;

function setup(filters = NO_FILTERS, layout: "cards" | "list" = "cards") {
  const onChange = vi.fn();
  const onLayout = vi.fn();
  render(<VaultFilters slots={slots} filters={filters} onChange={onChange} layout={layout} onLayout={onLayout} />);
  return { onChange, onLayout };
}

describe("VaultFilters", () => {
  it("sends the typed query", async () => {
    const { onChange } = setup();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search the Vault" }), "b");
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, query: "b" });
  });

  it("offers the slots' productions and categories and sends the chosen ones", async () => {
    const { onChange } = setup();
    const production = screen.getByRole("combobox", { name: "Production" });
    expect([...production.querySelectorAll("option")].map((o) => o.textContent)).toEqual([
      "Any production",
      "Weekend la mare",
      "Selly Show S2",
    ]);
    await userEvent.selectOptions(production, "Selly Show S2");
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, productionId: 2 });

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Category" }), "Coffee");
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, category: "coffee" });

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Integration level" }), "Hero");
    expect(onChange).toHaveBeenLastCalledWith({ ...NO_FILTERS, level: "hero" });
  });

  it("hides Clear filters while nothing is filtered", () => {
    setup();
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("clears every filter at once", async () => {
    const { onChange } = setup({ ...NO_FILTERS, query: "bolt", state: "reserved", category: "coffee" });
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onChange).toHaveBeenLastCalledWith(NO_FILTERS);
  });

  it("switches between Cards and List", async () => {
    const { onLayout } = setup();
    expect(screen.getByRole("button", { name: "Cards" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(screen.getByRole("button", { name: "List" }));
    expect(onLayout).toHaveBeenCalledWith("list");
  });
});
