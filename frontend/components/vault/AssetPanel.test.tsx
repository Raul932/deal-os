import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args), PATCH: vi.fn() },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { AssetPanel } from "./AssetPanel";

const { assets } = raw as VaultOverview;
const event = assets.find((a) => a.kind === "owned_event")!;
const track = assets.find((a) => a.kind === "music_sync")!;

describe("AssetPanel", () => {
  it("shows an event's price, partners with the rule, its deal and the scene it fits", () => {
    render(<AssetPanel asset={event} onEdit={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Beach, Please!");
    expect(screen.getByText("Event")).toBeInTheDocument();
    expect(screen.getByText("€25,000")).toBeInTheDocument();

    const partners = within(screen.getByRole("list", { name: "Partner brands" })).getAllByRole("listitem");
    expect(partners.map((p) => p.textContent)).toEqual(["Coca-Cola", "eMAG", "Lidl"]);
    expect(screen.getByText("A competitor of a partner is never offered this event.")).toBeInTheDocument();

    const deals = within(screen.getByRole("list", { name: "Deals that include this asset" })).getAllByRole("listitem");
    expect(deals).toHaveLength(1);
    expect(within(deals[0]!).getByText("Bolt Food")).toBeInTheDocument();
    expect(within(deals[0]!).getByRole("link", { name: "Deal #32" })).toHaveAttribute("href", "/offers/32");
    expect(within(deals[0]!).getByText("Draft")).toBeInTheDocument();
    expect(screen.getByText("In 1 deal")).toBeInTheDocument();

    const fits = within(screen.getByRole("list", { name: "Scenes it fits" })).getAllByRole("listitem");
    expect(fits).toHaveLength(1);
    expect(within(fits[0]!).getByRole("link", { name: "Weekend la mare · Scene 4" })).toHaveAttribute(
      "href",
      "/script-to-sponsors/1",
    );
    expect(fits[0]).toHaveTextContent("EXT. PLAJA VAMA VECHE - NOAPTE");
    expect(fits[0]).toHaveTextContent("The friends end the night at a beach festival stage.");
  });

  it("calls onEdit from Edit", async () => {
    const onEdit = vi.fn();
    render(<AssetPanel asset={event} onEdit={onEdit} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("shows a track's artist, views and video, with no partners and no deal or fit", () => {
    render(<AssetPanel asset={track} onEdit={vi.fn()} />);
    expect(screen.getByText("Catalog track")).toBeInTheDocument();
    expect(screen.getByText("DJ Project · 100.0M views on YouTube")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the video/ })).toHaveAttribute("href", track.url!);
    expect(screen.queryByText("Partner brands")).toBeNull();
    expect(screen.getByText("Not in a deal yet")).toBeInTheDocument();
    expect(screen.getByText("No script scene fits it yet.")).toBeInTheDocument();
  });

  it("shows a track's theme and categories", () => {
    render(<AssetPanel asset={track} onEdit={vi.fn()} categories={["beer"]} />);
    expect(screen.getByText(track.theme!)).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Categories it suits" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the song again" })).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("shows no theme on an event", () => {
    render(<AssetPanel asset={event} onEdit={vi.fn()} />);
    expect(screen.queryByText("What the song is about")).toBeNull();
    expect(screen.queryByRole("button", { name: /Read the song/ })).toBeNull();
  });
});
