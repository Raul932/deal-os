import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

import { VaultTiles } from "./VaultTiles";

const { totals } = raw as VaultOverview;

describe("VaultTiles", () => {
  it("shows the backend's count and value on each tile", () => {
    render(<VaultTiles totals={totals} state={null} onState={vi.fn()} />);
    const review = screen.getByRole("link", { name: /In review/ });
    expect(review).toHaveAttribute("href", "/script-to-sponsors");
    expect(review).toHaveTextContent("€61,000");
    expect(review).toHaveTextContent("5 slots");
    expect(review).toHaveTextContent("Review in Script-to-Sponsors");
    expect(screen.getByRole("button", { name: /Available/ })).toHaveTextContent("€39,000");
    expect(screen.getByRole("button", { name: /Available/ })).toHaveTextContent("2 slots");
    expect(screen.getByRole("button", { name: /Reserved/ })).toHaveTextContent("€15,000");
    expect(screen.getByRole("button", { name: /Reserved/ })).toHaveTextContent("1 slot");
    expect(screen.getByRole("button", { name: /Sold/ })).toHaveTextContent("€30,000");
  });

  it("filters by a status and clears it when pressed again", async () => {
    const onState = vi.fn();
    const { rerender } = render(<VaultTiles totals={totals} state={null} onState={onState} />);
    const reserved = () => screen.getByRole("button", { name: /Reserved/ });
    expect(reserved()).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(reserved());
    expect(onState).toHaveBeenLastCalledWith("reserved");

    rerender(<VaultTiles totals={totals} state="reserved" onState={onState} />);
    expect(reserved()).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(reserved());
    expect(onState).toHaveBeenLastCalledWith(null);
    await userEvent.click(screen.getByRole("button", { name: /Available/ }));
    expect(onState).toHaveBeenLastCalledWith("published");
  });
});
