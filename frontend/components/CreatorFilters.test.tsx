import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NO_FILTERS, type CreatorFilters as Filters, type FilterNotes } from "@/lib/creator-filters";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

import { CreatorFilters } from "./CreatorFilters";

const AGENCIES = [
  { id: 9, name: "Cat Music" },
  { id: 7, name: "Global Records" },
];

function toolbar(filters: Partial<Filters> = {}, shown = 4, total = 4) {
  return render(
    <CreatorFilters filters={{ ...NO_FILTERS, ...filters }} agencies={AGENCIES} shown={shown} total={total} />,
  );
}

const lastUrl = () => replace.mock.lastCall?.[0] as string | undefined;

describe("CreatorFilters", () => {
  beforeEach(() => replace.mockReset());

  it("shows the count and no Clear filters without a filter", () => {
    toolbar({ sort: "views" });
    expect(screen.getByRole("status")).toHaveTextContent("4 creators of 4");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it.each([
    ["Platform", "tiktok", "/creators?platform=tiktok"],
    ["Agency", "7", "/creators?agency=7"],
    ["List", "watchlist", "/creators?list=watchlist"],
    ["Price tier", "micro", "/creators?tier=micro"],
    ["Audience", "35+", "/creators?age=35%2B"],
    ["Sort", "engagement", "/creators?sort=engagement"],
  ])("the %s select writes its key to the URL", async (label, value, url) => {
    toolbar();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: label }), value);
    expect(replace).toHaveBeenCalledOnce();
    expect(lastUrl()).toBe(url);
  });

  it.each([
    ["Platform", "All"],
    ["Agency", "All"],
    ["List", "All"],
    ["Price tier", "All"],
    ["Audience", "All"],
    ["Sort", "Roster first"],
  ])("the %s pill shows %s when it is not set", (label, text) => {
    toolbar();
    const select = screen.getByRole("combobox", { name: label }) as HTMLSelectElement;
    expect(select.selectedOptions[0]).toHaveTextContent(text);
  });

  it("keeps the other filters when one changes, and All removes its key", async () => {
    toolbar({ list: "roster", tier: "top" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Price tier" }), "");
    expect(lastUrl()).toBe("/creators?list=roster");
  });

  it("the Active cooldown checkbox writes cooldown=1", async () => {
    toolbar({ list: "roster" });
    await userEvent.click(screen.getByRole("checkbox", { name: "Active cooldown" }));
    expect(lastUrl()).toBe("/creators?list=roster&cooldown=1");
  });

  it("the search writes q once typing stops", async () => {
    toolbar({ platform: "youtube" });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search creators" }), "ștefan");
    await waitFor(() => expect(replace).toHaveBeenCalled());
    expect(replace).toHaveBeenCalledOnce();
    expect(lastUrl()).toBe("/creators?q=%C8%99tefan&platform=youtube");
  });

  it("does not write the URL for a search it already shows", async () => {
    toolbar({ q: "anda" });
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(replace).not.toHaveBeenCalled();
  });

  it("says how many creators the filters hide or only estimate", () => {
    const notes: FilterNotes = { noTier: 3, noAge: 1, estimated: 2 };
    render(<CreatorFilters filters={{ ...NO_FILTERS, tier: "mid", age: "18-24" }} agencies={AGENCIES} shown={2} total={9} notes={notes} />);
    expect(screen.getByText("3 creators without a tier hidden (no views yet)")).toBeInTheDocument();
    expect(screen.getByText("1 creator without an audience age hidden")).toBeInTheDocument();
    expect(screen.getByText("2 of the listed rest on an estimated audience")).toBeInTheDocument();
  });

  it("shows no note without counts", () => {
    toolbar({ tier: "mid" });
    expect(screen.queryByText(/hidden|estimated/)).toBeNull();
  });

  it("Clear filters goes to /creators and empties the search", async () => {
    toolbar({ q: "anda", cooldown: true }, 0, 4);
    expect(screen.getByRole("status")).toHaveTextContent("0 creators of 4");
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(lastUrl()).toBe("/creators");
    expect(screen.getByRole("searchbox", { name: "Search creators" })).toHaveValue("");
  });

  it("takes a search the URL changed from outside, as after the empty state's link", () => {
    const { rerender } = toolbar({ q: "nobody" }, 0, 4);
    rerender(<CreatorFilters filters={NO_FILTERS} agencies={AGENCIES} shown={4} total={4} />);
    expect(screen.getByRole("searchbox", { name: "Search creators" })).toHaveValue("");
  });
});
