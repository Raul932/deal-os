import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import suggestion from "../../../contracts/mocks/sponsor_suggestion.json";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { AddSponsor } from "./AddSponsor";

const ok = (data: unknown, status = 200) => Promise.resolve({ data, response: new Response(null, { status }) });
const fail = (status: number, detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status }) });

let suggest: () => Promise<unknown>;
let save: () => Promise<unknown>;
beforeEach(() => {
  suggest = () => ok(suggestion);
  save = () => ok({ id: 9 }, 201);
  post.mockImplementation((path: string) => (path === "/api/sponsors/suggest" ? suggest() : save()));
});
afterEach(() => vi.clearAllMocks());

const brand = () => screen.getByRole("textbox", { name: "Sponsor brand" });
const category = () => screen.getByRole("combobox", { name: "Category" });
const saveButton = () => screen.getByRole("button", { name: /Save sponsor|Saving/ });

async function suggestFor(name: string) {
  render(<AddSponsor knownCategories={["fashion"]} />);
  await userEvent.type(brand(), name);
  await userEvent.click(screen.getByRole("button", { name: "Suggest details" }));
}
const saveBody = () => post.mock.calls.find((c) => c[0] === "/api/sponsors")?.[1];

describe("AddSponsor: suggestion", () => {
  it("keeps Suggest disabled for a blank name", async () => {
    render(<AddSponsor knownCategories={[]} />);
    await userEvent.type(brand(), "   ");
    expect(screen.getByRole("button", { name: "Suggest details" })).toBeDisabled();
  });

  it("asks for a suggestion and shows the loading state", async () => {
    suggest = () => new Promise(() => {});
    await suggestFor("Pepsi");
    expect(post).toHaveBeenCalledWith("/api/sponsors/suggest", { body: { brand: "Pepsi" } });
    expect(screen.getByRole("button", { name: /Suggesting/ })).toBeDisabled();
    expect(screen.getByLabelText("Loading suggestion")).toHaveAttribute("aria-busy", "true");
    expect(brand()).toBeDisabled();
  });

  it("shows the draft to check, with the brand locked", async () => {
    await suggestFor("Pepsi");
    expect(await screen.findByText("Suggested details. Check them before saving.")).toBeInTheDocument();
    expect(category()).toHaveValue("soft_drinks");
    const competitors = screen.getByRole("group", { name: "Competitors" });
    for (const c of ["Coca-Cola", "Fanta", "Dorna"]) expect(within(competitors).getByText(c)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Cooldown: 60 days/ })).toBeInTheDocument();
    const variants = screen.getByRole("group", { name: "Name variants" });
    for (const v of ["Pepsi Max", "PepsiCo"]) expect(within(variants).getByText(v)).toBeInTheDocument();
    expect(screen.getByText("Adjacent: energy_drinks")).toBeInTheDocument();
    expect(brand()).toHaveAttribute("readonly");
  });

  it("offers the known categories plus the suggested one as hints", async () => {
    await suggestFor("Pepsi");
    await screen.findByText("Suggested details. Check them before saving.");
    const options = [...document.querySelectorAll("datalist option")].map((o) => o.getAttribute("value"));
    expect(options).toEqual(["fashion", "soft_drinks"]);
  });
});

describe("AddSponsor: edit and save", () => {
  it("saves the edited draft, then resets and refreshes", async () => {
    await suggestFor("Pepsi");
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.click(screen.getByRole("button", { name: "Remove Dorna" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Competitors" }), "Red Bull{Enter}");
    await userEvent.click(screen.getByRole("button", { name: /Cooldown: 60 days/ }));
    const days = screen.getByRole("spinbutton", { name: "Cooldown in days" });
    await userEvent.clear(days);
    await userEvent.type(days, "30");
    await userEvent.click(saveButton());
    expect(saveBody()).toEqual({
      body: {
        brand: "Pepsi",
        category: "soft_drinks",
        competitors: ["Coca-Cola", "Fanta", "Red Bull"],
        cooldown_days: 30,
        adjacent_categories: ["energy_drinks"],
        name_variants: ["Pepsi", "Pepsi Max", "PepsiCo"],
        budget_tier: "mid",
        is_ecosystem_partner: false,
      },
    });
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(brand()).toHaveValue("");
    expect(brand()).not.toHaveAttribute("readonly");
  });

  it("saves chip text typed but not yet committed when Save is clicked", async () => {
    await suggestFor("Pepsi");
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Competitors" }), "Coca-Cola");
    await userEvent.click(saveButton());
    expect(saveBody().body.competitors).toContain("Coca-Cola");
  });

  it("works for a brand that is not in the seed catalog", async () => {
    suggest = () => ok({ ...suggestion, category: "home_decor", competitors: ["IKEA"], name_variants: ["Zara Home"] });
    await suggestFor("Zara Home");
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.click(saveButton());
    expect(saveBody()?.body).toMatchObject({ brand: "Zara Home", category: "home_decor", competitors: ["IKEA"] });
  });

  it("refuses a cooldown outside 0 to 365", async () => {
    await suggestFor("Pepsi");
    await userEvent.click(await screen.findByRole("button", { name: /Cooldown: 60 days/ }));
    const days = screen.getByRole("spinbutton", { name: "Cooldown in days" });
    await userEvent.clear(days);
    await userEvent.type(days, "400");
    expect(screen.getByText("Whole days, 0 to 365")).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
  });

  it("refuses an empty category", async () => {
    await suggestFor("Pepsi");
    await userEvent.clear(await screen.findByRole("combobox", { name: "Category" }));
    expect(saveButton()).toBeDisabled();
  });

  it("sends one save while the first is pending", async () => {
    save = () => new Promise(() => {});
    await suggestFor("Pepsi");
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.click(saveButton());
    expect(screen.getByRole("button", { name: /Saving/ })).toBeDisabled();
    await userEvent.click(saveButton());
    expect(post.mock.calls.filter((c) => c[0] === "/api/sponsors")).toHaveLength(1);
  });

  it("shows an unknown category under Category and keeps the draft", async () => {
    save = () => fail(422, "Unknown category: sodas");
    await suggestFor("Pepsi");
    const field = await screen.findByRole("combobox", { name: "Category" });
    await userEvent.clear(field);
    await userEvent.type(field, "sodas");
    await userEvent.click(saveButton());
    expect(await screen.findByText("Unknown category: sodas")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("shows a clash above Save and keeps the draft", async () => {
    save = () => fail(409, "Pepsi Max is already in the catalog");
    await suggestFor("Pepsi");
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.click(saveButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Pepsi Max is already in the catalog");
    expect(category()).toHaveValue("soft_drinks");
  });

  it("discards the draft", async () => {
    await suggestFor("Pepsi");
    await userEvent.click(await screen.findByRole("button", { name: "Discard" }));
    expect(brand()).toHaveValue("");
    expect(screen.queryByRole("combobox", { name: "Category" })).toBeNull();
  });
});

describe("AddSponsor: suggestion fails", () => {
  beforeEach(() => {
    suggest = () => fail(502, "The model did not answer");
  });

  it("shows the error and retries", async () => {
    await suggestFor("Pepsi");
    expect(await screen.findByRole("alert")).toHaveTextContent("The model did not answer");
    suggest = () => ok(suggestion);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Suggested details. Check them before saving.")).toBeInTheDocument();
    expect(post.mock.calls.filter((c) => c[0] === "/api/sponsors/suggest")).toHaveLength(2);
  });

  it("lets the user fill the draft by hand", async () => {
    await suggestFor("Pepsi");
    await userEvent.click(await screen.findByRole("button", { name: "Fill in by hand" }));
    expect(screen.getByText("Fill in the details, then save.")).toBeInTheDocument();
    expect(screen.queryByText("Suggested details. Check them before saving.")).toBeNull();
    expect(category()).toHaveValue("");
    expect(screen.getByRole("button", { name: /Cooldown: 60 days/ })).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
  });
});

describe("AddSponsor: from the analyzer", () => {
  it("asks for a suggestion at once for the brand it is given", async () => {
    render(<AddSponsor knownCategories={[]} initialBrand="Brand X" />);
    expect(await screen.findByText("Suggested details. Check them before saving.")).toBeInTheDocument();
    expect(post.mock.calls.filter((c) => c[0] === "/api/sponsors/suggest")).toEqual([
      ["/api/sponsors/suggest", { body: { brand: "Brand X" } }],
    ]);
    expect(brand()).toHaveValue("Brand X");
  });

  it("calls onSaved after the save instead of refreshing the page", async () => {
    const onSaved = vi.fn();
    render(<AddSponsor knownCategories={[]} initialBrand="Brand X" onSaved={onSaved} />);
    await screen.findByText("Suggested details. Check them before saving.");
    await userEvent.click(saveButton());
    expect(onSaved).toHaveBeenCalledWith({ id: 9 });
    expect(refresh).not.toHaveBeenCalled();
  });
});
