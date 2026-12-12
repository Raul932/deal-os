import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

import { VaultAssets } from "./VaultAssets";

const { assets } = raw as VaultOverview;
const event = assets.find((a) => a.kind === "owned_event")!;
const track = assets.find((a) => a.kind === "music_sync")!;

describe("VaultAssets", () => {
  it("shows an event's description, price, deals and fits", () => {
    render(<VaultAssets title="Events" kind="owned_event" assets={[event]} selectedId={null} onSelect={vi.fn()} />);
    const group = screen.getByRole("region", { name: "Events" });
    expect(within(group).getByText("Not exclusive: several brands can buy the same one.")).toBeInTheDocument();
    expect(within(group).getByText("1 event")).toBeInTheDocument();
    const row = within(group).getByRole("button", { name: /Beach, Please!/ });
    expect(row).toHaveTextContent(event.description);
    expect(row).toHaveTextContent("€25,000");
    expect(row).toHaveTextContent("In 1 deal");
    expect(row).toHaveTextContent("Fits 1 scene");
  });

  it("shows a track's views and artist, and no fit line without fits", () => {
    render(
      <VaultAssets title="Catalog tracks" kind="music_sync" assets={[track]} selectedId={track.id} onSelect={vi.fn()} />,
    );
    const row = screen.getByRole("button", { name: /Slabiciuni/ });
    expect(row).toHaveTextContent("100.0M views on YouTube · DJ Project");
    expect(row).toHaveTextContent("Not in a deal yet");
    expect(row).not.toHaveTextContent("Fits");
    expect(row).toHaveAttribute("aria-current", "true");
  });

  it("calls onSelect with the asset's id", async () => {
    const onSelect = vi.fn();
    render(<VaultAssets title="Events" kind="owned_event" assets={[event]} selectedId={null} onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: /Beach, Please!/ }));
    expect(onSelect).toHaveBeenCalledWith(event.id);
  });

  it("renders nothing when empty, or the empty line when one is given", () => {
    const { container, rerender } = render(
      <VaultAssets title="Events" kind="owned_event" assets={[]} selectedId={null} onSelect={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
    rerender(
      <VaultAssets title="Events" kind="owned_event" assets={[]} selectedId={null} onSelect={vi.fn()} empty="No event yet." />,
    );
    expect(screen.getByText("No event yet.")).toBeInTheDocument();
  });
});
