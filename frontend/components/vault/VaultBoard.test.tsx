import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import sponsors from "../../../contracts/mocks/sponsors.json";
import raw from "../../../contracts/mocks/vault_overview.json";
import { LAYOUT_KEY, type OwnAsset, type Sponsor, type VaultOverview } from "@/lib/vault";

const get = vi.fn();
const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  // The preview's product-image check never answers by default: other tests are about the board.
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PATCH: vi.fn(),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { VaultBoard } from "./VaultBoard";

const overview = raw as VaultOverview;
const slotButtons = () => screen.getAllByRole("button").filter((b) => /Scene \d/.test(b.textContent ?? ""));
const panel = () => screen.getByRole("region", { name: /·/ });

beforeEach(() => {
  window.localStorage.clear();
  vi.clearAllMocks();
  get.mockReset();
  get.mockImplementation(() => new Promise(() => {}));
});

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
      screen.getByText("Pick a slot or an asset to see what it is worth and where it is being sold."),
    ).toBeInTheDocument();
  });
});

describe("VaultBoard tabs and own assets", () => {
  const tab = (name: RegExp) => screen.getByRole("tab", { name });
  // The groups of the list (the panel is a region too, outside the tab panel).
  const groups = () =>
    within(screen.getByRole("tabpanel"))
      .queryAllByRole("region")
      .map((r) => r.getAttribute("aria-label"));

  it("counts every tab and shows placements, then events, then tracks under All", () => {
    render(<VaultBoard overview={overview} />);
    expect(tab(/^All/)).toHaveAttribute("aria-selected", "true");
    expect(tab(/^All/)).toHaveTextContent("6");
    expect(tab(/^Placements/)).toHaveTextContent("4");
    expect(tab(/^Events/)).toHaveTextContent("1");
    expect(tab(/^Catalog tracks/)).toHaveTextContent("1");
    expect(groups()).toEqual(["Weekend la mare", "Selly Show S2", "Events", "Catalog tracks"]);
  });

  it("shows only the events on the Events tab, without the placement filters", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(tab(/^Events/));
    expect(tab(/^Events/)).toHaveAttribute("aria-selected", "true");
    expect(groups()).toEqual(["Events"]);
    expect(slotButtons()).toHaveLength(0);
    expect(screen.queryByRole("combobox", { name: "Production" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Category" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Integration level" })).toBeNull();
  });

  it("clears the placement filters when Events is chosen, and a status tile goes back to Placements", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(screen.getByRole("button", { name: /^Reserved/ }));
    await userEvent.click(tab(/^Events/));
    expect(screen.getByRole("button", { name: /^Reserved/ })).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(screen.getByRole("button", { name: /^Sold/ }));
    expect(tab(/^Placements/)).toHaveAttribute("aria-selected", "true");
    expect(slotButtons()).toHaveLength(1);
    expect(groups()).not.toContain("Events");
  });

  it("hides the asset groups under a category filter on All", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Category" }), "coffee");
    expect(slotButtons()).toHaveLength(1);
    expect(groups()).not.toContain("Events");
    expect(groups()).not.toContain("Catalog tracks");
    expect(screen.getByText("Events and catalog tracks are hidden while a placement filter is on.")).toBeInTheDocument();
  });

  it("finds an asset by name with the search", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search the Vault" }), "beach");
    expect(screen.getByRole("button", { name: /Beach, Please!/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Slabiciuni/ })).toBeNull();
  });

  it("opens an asset in the panel and its Edit opens the form", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(screen.getByRole("button", { name: /Beach, Please!/ }));
    expect(screen.getByRole("button", { name: /Beach, Please!/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("A competitor of a partner is never offered this event.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(await screen.findByRole("heading", { name: "Edit Beach, Please! (mock)" })).toBeInTheDocument();
  });

  it("opens an empty form from Add an asset", async () => {
    render(<VaultBoard overview={overview} />);
    await userEvent.click(screen.getByRole("button", { name: "Add an asset" }));
    expect(await screen.findByRole("heading", { name: "Add an asset" })).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue("");
  });

  it("keeps No published slots yet and the assets when no slot is published", () => {
    render(<VaultBoard overview={{ ...overview, slots: [] }} />);
    expect(screen.getByText("No published slots yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Script-to-Sponsors" })).toHaveAttribute("href", "/script-to-sponsors");
    expect(groups()).toEqual(["Events", "Catalog tracks"]);
    expect(screen.getByRole("button", { name: /Beach, Please!/ })).toHaveAttribute("aria-current", "true");
  });

  it("offers the slot's suggested brands, then the catalog brands of its category, in the preview", async () => {
    render(<VaultBoard overview={overview} sponsors={sponsors as Sponsor[]} />);
    // Slot 7 (soft drinks) suggests Coca-Cola and blocks Pepsi; its Pepsi preview lists Pepsi last.
    const brandsIn = () =>
      within(within(panel()).getByRole("combobox", { name: "Brand for the preview" }))
        .getAllByRole("option")
        .map((o) => o.textContent);
    expect(within(panel()).getByRole("region", { name: "Concept preview" })).toBeInTheDocument();
    expect(brandsIn()).toEqual(["Coca-Cola", "Pepsi", "Other brand…"]);
    // Slot 8 (food delivery) suggests Bolt Food and Tazz; the catalog adds Wolt and Glovo.
    await userEvent.click(slotButtons()[1]!);
    expect(brandsIn()).toEqual(["Bolt Food", "Tazz", "Wolt", "Glovo", "Other brand…"]);
  });
});

describe("VaultBoard catalog tracks", () => {
  const track = overview.assets.find((a) => a.kind === "music_sync")!;
  const ok = (data: unknown, status = 200) => Promise.resolve({ data, response: new Response(null, { status }) });

  it("reads a track just added, once, when it reaches the list", async () => {
    const added: OwnAsset = {
      ...track,
      id: 9,
      key: "asset-9",
      name: "Unreleased demo",
      content_item_id: null,
      theme: null,
      categories: [],
      category_reasons: {},
      categories_source: "none",
    };
    get.mockImplementation(() => ok([]));
    post.mockImplementation((url: string) =>
      url === "/api/own-assets" ? ok(added, 201) : new Promise(() => {}),
    );
    const { rerender } = render(<VaultBoard overview={overview} categories={["beer"]} />);
    await userEvent.click(screen.getByRole("button", { name: "Add an asset" }));
    await userEvent.click(await screen.findByRole("button", { name: "Catalog track" }));
    await userEvent.type(screen.getByLabelText("Name"), "Unreleased demo");
    await userEvent.type(screen.getByLabelText("Price"), "3000");
    await userEvent.click(screen.getByRole("button", { name: "Save asset" }));
    expect(await screen.findByText("Saved Unreleased demo.")).toBeInTheDocument();

    // The refreshed page data brings the new track: its panel reads the song.
    rerender(<VaultBoard overview={{ ...overview, assets: [...overview.assets, added] }} categories={["beer"]} />);
    const reads = () => post.mock.calls.filter(([url]) => url === "/api/own-assets/{asset_id}/read");
    expect(reads()).toHaveLength(1);
    expect(reads()[0]![1]).toMatchObject({ params: { path: { asset_id: 9 } } });
    expect(screen.getByText("Reading the song…")).toBeInTheDocument();
  });

  it("does not read a track again after a failed first read, when it is selected again", async () => {
    const added: OwnAsset = {
      ...track,
      id: 9,
      key: "asset-9",
      name: "Unreleased demo",
      content_item_id: null,
      theme: null,
      categories: [],
      category_reasons: {},
      categories_source: "none",
    };
    get.mockImplementation(() => ok([]));
    post.mockImplementation((url: string) =>
      url === "/api/own-assets"
        ? ok(added, 201)
        : Promise.resolve({ error: { detail: "The model failed twice" }, response: new Response(null, { status: 502 }) }),
    );
    const { rerender } = render(<VaultBoard overview={overview} categories={["beer"]} />);
    await userEvent.click(screen.getByRole("button", { name: "Add an asset" }));
    await userEvent.click(await screen.findByRole("button", { name: "Catalog track" }));
    await userEvent.type(screen.getByLabelText("Name"), "Unreleased demo");
    await userEvent.type(screen.getByLabelText("Price"), "3000");
    await userEvent.click(screen.getByRole("button", { name: "Save asset" }));
    expect(await screen.findByText("Saved Unreleased demo.")).toBeInTheDocument();
    rerender(<VaultBoard overview={{ ...overview, assets: [...overview.assets, added] }} categories={["beer"]} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The model failed twice");
    const reads = () => post.mock.calls.filter(([url]) => url === "/api/own-assets/{asset_id}/read");
    expect(reads()).toHaveLength(1);

    await userEvent.click(screen.getByRole("button", { name: /Slabiciuni/ }));
    await userEvent.click(screen.getByRole("button", { name: /Unreleased demo/ }));
    expect(screen.getByRole("button", { name: "Read the song" })).toBeEnabled();
    expect(reads()).toHaveLength(1);
  });

  it("does not read a track opened from the list", async () => {
    render(<VaultBoard overview={overview} categories={["beer"]} />);
    await userEvent.click(screen.getByRole("button", { name: /Slabiciuni/ }));
    expect(screen.getByText(track.theme!)).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
});
