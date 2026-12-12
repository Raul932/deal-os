import { describe, expect, it } from "vitest";
import raw from "../../contracts/mocks/vault_overview.json";
import {
  NO_FILTERS,
  assetCount,
  assetDealsLine,
  assetsOf,
  categoriesOf,
  dealsHeading,
  filterSlots,
  groupByProduction,
  holdLine,
  localToday,
  startOfferBlock,
  holders,
  isFiltered,
  narrowsPlacements,
  parseLayout,
  dealRoomHref,
  previewBrands,
  productionsOf,
  showsAsset,
  slotCount,
  tabCounts,
  viewsLabel,
  type VaultOverview,
} from "./vault";

const overview = raw as VaultOverview;
const slots = overview.slots;
const byId = (id: number) => slots.find((s) => s.id === id)!;
const ids = (list: readonly { id: number }[]) => list.map((s) => s.id);

// The fixture: 7 available, no deal; 8 available, one Draft deal (Bolt Food);
// 11 reserved by two Sent deals; 12 sold to a Won deal, with a Sent deal that no longer holds it.
describe("filterSlots", () => {
  it("returns every slot without filters", () => {
    expect(ids(filterSlots(slots, NO_FILTERS))).toEqual([7, 8, 11, 12]);
  });

  it("finds a slot by a brand in its deals or its suggested brands", () => {
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "bolt" }))).toEqual([8]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "JACOBS" }))).toEqual([11]);
  });

  it("matches a heading with diacritics from a query without them", () => {
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "studentesc" }))).toEqual([8]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "plaja" }))).toEqual([7]);
  });

  it("matches the category label, the production and the level", () => {
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "soft drinks" }))).toEqual([7]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "selly" }))).toEqual([11, 12]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, query: "hero" }))).toEqual([8, 12]);
  });

  it("keeps only the slots in the chosen state", () => {
    expect(ids(filterSlots(slots, { ...NO_FILTERS, state: "reserved" }))).toEqual([11]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, state: "published" }))).toEqual([7, 8]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, state: "sold" }))).toEqual([12]);
  });

  it("combines production, category and level", () => {
    expect(ids(filterSlots(slots, { ...NO_FILTERS, productionId: 2, category: "coffee" }))).toEqual([11]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, productionId: 1, category: "coffee" }))).toEqual([]);
    expect(ids(filterSlots(slots, { ...NO_FILTERS, productionId: 1, level: "hero" }))).toEqual([8]);
  });
});

describe("isFiltered", () => {
  it("is false for no filters and a blank query, true for any filter", () => {
    expect(isFiltered(NO_FILTERS)).toBe(false);
    expect(isFiltered({ ...NO_FILTERS, query: "  " })).toBe(false);
    expect(isFiltered({ ...NO_FILTERS, query: "x" })).toBe(true);
    expect(isFiltered({ ...NO_FILTERS, state: "sold" })).toBe(true);
    expect(isFiltered({ ...NO_FILTERS, productionId: 1 })).toBe(true);
  });
});

describe("holders and holdLine", () => {
  it("names the holding deals' brands, in deal order", () => {
    expect(holders(byId(11))).toEqual(["Jacobs", "Nescafé"]);
    expect(holders(byId(12))).toEqual(["Vodafone"]);
    expect(holders(byId(8))).toEqual([]);
  });

  it("says who holds the slot, that its deals are not sent, or that it is in no deal", () => {
    expect(holdLine(byId(11))).toBe("Jacobs, Nescafé");
    expect(holdLine(byId(8))).toBe("In 1 deal, not sent");
    expect(holdLine(byId(7))).toBe("Not in a deal yet");
  });

  it("does not call a released Sent deal unsent", () => {
    const released = {
      ...byId(8),
      deals: [{ ...byId(8).deals[0]!, status: "sent" as const, released: true }],
    };
    expect(holdLine(released)).toBe("In 1 deal, none holds it");
  });
});

describe("dealsHeading", () => {
  it("names the buyer, the reserving deals, unsent deals or no deal", () => {
    expect(dealsHeading(byId(12))).toBe("Sold to Vodafone");
    expect(dealsHeading(byId(11))).toBe("Reserved by 2 deals");
    expect(dealsHeading(byId(8))).toBe("In 1 deal, none sent");
    expect(dealsHeading(byId(7))).toBe("Not in a deal yet");
  });
});

describe("grouping and filter options", () => {
  it("groups by production in input order", () => {
    const groups = groupByProduction(slots);
    expect(groups.map((g) => [g.title, g.type, ids(g.slots)])).toEqual([
      ["Weekend la mare", "film", [7, 8]],
      ["Selly Show S2", "youtube_show", [11, 12]],
    ]);
    const reversed = groupByProduction([...slots].reverse());
    expect(reversed.map((g) => g.productionId)).toEqual([2, 1]);
    expect(ids(reversed[0]!.slots)).toEqual([12, 11]);
  });

  it("lists the productions and the sorted, unique categories", () => {
    expect(productionsOf(slots)).toEqual([
      { id: 1, title: "Weekend la mare" },
      { id: 2, title: "Selly Show S2" },
    ]);
    expect(categoriesOf([...slots, slots[0]!])).toEqual(["coffee", "food_delivery", "soft_drinks", "telecom"]);
  });
});

describe("small helpers", () => {
  it("reads a stored layout, Cards by default", () => {
    expect(parseLayout("list")).toBe("list");
    expect(parseLayout("cards")).toBe("cards");
    expect(parseLayout(null)).toBe("cards");
    expect(parseLayout("grid")).toBe("cards");
  });

  it("counts slots", () => {
    expect(slotCount(1)).toBe("1 slot");
    expect(slotCount(3)).toBe("3 slots");
  });
});

// The fixture's assets: 1 "Beach, Please!" (event, one Draft deal, one fit);
// 3 "Slabiciuni" by DJ Project (track, no deal, no fit).
describe("own assets", () => {
  const { assets } = overview;
  const event = assets.find((a) => a.kind === "owned_event")!;
  const track = assets.find((a) => a.kind === "music_sync")!;

  it("labels views in millions and thousands", () => {
    expect(viewsLabel(99985842)).toBe("100.0M views");
    expect(viewsLabel(52300)).toBe("52.3K views");
    expect(viewsLabel(999)).toBe("999 views");
    expect(viewsLabel(1)).toBe("1 view");
  });

  it("filters assets by kind and by a folded name or artist", () => {
    expect(ids(assetsOf(assets, "owned_event", ""))).toEqual([event.id]);
    expect(ids(assetsOf(assets, "music_sync", ""))).toEqual([track.id]);
    expect(ids(assetsOf(assets, "owned_event", "BEACH"))).toEqual([event.id]);
    expect(ids(assetsOf(assets, "music_sync", "slăbiciuni"))).toEqual([track.id]);
    expect(ids(assetsOf(assets, "music_sync", "dj project"))).toEqual([track.id]);
    expect(assetsOf(assets, "owned_event", "slabiciuni")).toEqual([]);
  });

  it("counts every tab over the whole overview", () => {
    expect(tabCounts(overview)).toEqual({ all: 6, placements: 4, events: 1, tracks: 1 });
  });

  it("says whether the board shows an asset", () => {
    expect(showsAsset("all", NO_FILTERS, track)).toBe(true);
    expect(showsAsset("tracks", NO_FILTERS, track)).toBe(true);
    expect(showsAsset("events", NO_FILTERS, track)).toBe(false);
    expect(showsAsset("placements", NO_FILTERS, track)).toBe(false);
    expect(showsAsset("all", { ...NO_FILTERS, category: "coffee" }, track)).toBe(false);
    expect(showsAsset("all", { ...NO_FILTERS, query: "beach" }, track)).toBe(false);
  });

  it("knows which filters describe placements only", () => {
    expect(narrowsPlacements(NO_FILTERS)).toBe(false);
    expect(narrowsPlacements({ ...NO_FILTERS, query: "beach" })).toBe(false);
    expect(narrowsPlacements({ ...NO_FILTERS, state: "sold" })).toBe(true);
    expect(narrowsPlacements({ ...NO_FILTERS, level: "hero" })).toBe(true);
  });

  it("words deal and asset counts", () => {
    expect(assetDealsLine(0)).toBe("Not in a deal yet");
    expect(assetDealsLine(1)).toBe("In 1 deal");
    expect(assetDealsLine(3)).toBe("In 3 deals");
    expect(assetCount("owned_event", 1)).toBe("1 event");
    expect(assetCount("music_sync", 2)).toBe("2 tracks");
  });
});

describe("dealRoomHref", () => {
  it("puts the brand and category in the Deal Room's search params, spaces as %20", () => {
    expect(dealRoomHref("Bolt Food", "food_delivery")).toBe("/deal-room?brand=Bolt%20Food&category=food_delivery");
  });
  it("encodes what a URL would break on and leaves out a blank brand", () => {
    expect(dealRoomHref("H&M ", "fashion")).toBe("/deal-room?brand=H%26M&category=fashion");
    expect(dealRoomHref("  ", "fashion")).toBe("/deal-room?category=fashion");
  });
});

describe("previewBrands", () => {
  const sponsor = (brand: string, category: string) => ({ brand, category });

  it("lists the suggested brands, then the catalog brands of the slot's category, each once", () => {
    const sponsors = [
      sponsor("Glovo", "food_delivery"),
      sponsor("TAZZ", "food_delivery"),
      sponsor("Pepsi", "soft_drinks"),
      sponsor("Wolt", "Food_Delivery"),
    ];
    expect(previewBrands(byId(8), sponsors)).toEqual(["Bolt Food", "Tazz", "Glovo", "Wolt"]);
  });

  it("leaves out a brand blocked on the slot", () => {
    // Slot 7 suggests Coca-Cola and blocks Pepsi.
    const sponsors = [sponsor("Pepsi", "soft_drinks"), sponsor("Fanta", "soft_drinks")];
    expect(previewBrands(byId(7), sponsors)).toEqual(["Coca-Cola", "Fanta"]);
  });

  it("is the suggested brands alone with no catalog", () => {
    expect(previewBrands(byId(8), [])).toEqual(["Bolt Food", "Tazz"]);
  });
});

describe("startOfferBlock (#142)", () => {
  const ok = { status: "published" as const, safety_flag: false, available_from: null, available_to: null };
  it("is null for a published, safe slot inside its dates", () => {
    expect(startOfferBlock(ok, "2026-12-12")).toBeNull();
    expect(startOfferBlock({ ...ok, available_from: "2026-12-12", available_to: "2026-12-12" }, "2026-12-12")).toBeNull();
  });
  it("gives a reason for each slot Tier 2 would leave out", () => {
    expect(startOfferBlock({ ...ok, status: "reserved" as const }, "2026-12-12")).toMatch(/Reserved/);
    expect(startOfferBlock({ ...ok, status: "sold" as const }, "2026-12-12")).toMatch(/sold/);
    expect(startOfferBlock({ ...ok, status: "draft" as const }, "2026-12-12")).toMatch(/not published/);
    expect(startOfferBlock({ ...ok, safety_flag: true }, "2026-12-12")).toMatch(/unsafe/);
    expect(startOfferBlock({ ...ok, available_from: "2026-12-13" }, "2026-12-12")).toMatch(/until 2026-12-13/);
    expect(startOfferBlock({ ...ok, available_to: "2026-12-11" }, "2026-12-12")).toMatch(/ended on 2026-12-11/);
  });
  it("localToday writes the local date as YYYY-MM-DD", () => {
    expect(localToday(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});
