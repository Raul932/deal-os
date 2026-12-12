import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../contracts/mocks/pricing_rules.json";

import type { PricingRulesView } from "@/lib/pricing-rules";

const put = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PUT: (...args: unknown[]) => put(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { PricingRules } from "./PricingRules";

const view = fixture as PricingRulesView;
const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
const fail = (status: number, detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status }) });

let answer: () => Promise<unknown>;
beforeEach(() => {
  answer = () => ok(view);
  put.mockImplementation(() => answer());
});
afterEach(() => vi.clearAllMocks());

const field = (name: string) => screen.getByRole("textbox", { name });
const saveButton = () => screen.getByRole("button", { name: /Save pricing rules|Saving/ });
const sentBody = () => put.mock.calls[0]?.[1]?.body;

describe("PricingRules", () => {
  it("shows one row per category with its own default, then the other two", () => {
    render(<PricingRules initial={view} />);
    expect(field("Energy drinks")).toHaveValue("1.15");
    expect(field("Beer")).toHaveValue("1.4");
    expect(field("Betting")).toHaveValue("1.8");
    expect(screen.getAllByRole("button", { name: /^Remove / })).toHaveLength(3);
    expect(field("All other categories")).toHaveValue("1");
    expect(field("Ecosystem partner discount")).toHaveValue("0.9");
  });

  it("removes a row and saves without it", async () => {
    render(<PricingRules initial={view} />);
    await userEvent.click(screen.getByRole("button", { name: "Remove Beer" }));
    expect(screen.queryByRole("textbox", { name: "Beer" })).toBeNull();
    await userEvent.click(saveButton());
    expect(put).toHaveBeenCalledWith("/api/pricing-rules", {
      body: { other_factor: 1, partner_factor: 0.9, category_factors: { energy_drinks: 1.15, betting: 1.8 } },
    });
  });

  it("saves edited values, then says so and refreshes", async () => {
    render(<PricingRules initial={view} />);
    await userEvent.clear(field("Betting"));
    await userEvent.type(field("Betting"), "2.5");
    await userEvent.clear(field("Ecosystem partner discount"));
    await userEvent.type(field("Ecosystem partner discount"), "0.8");
    answer = () => ok({ ...view, partner_factor: 0.8, category_factors: { ...view.category_factors, betting: 2.5 } });
    await userEvent.click(saveButton());
    expect(sentBody()).toEqual({
      other_factor: 1,
      partner_factor: 0.8,
      category_factors: { energy_drinks: 1.15, beer: 1.4, betting: 2.5 },
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Saved. The next offer run uses these rules.");
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(field("Betting")).toHaveValue("2.5");
  });

  it("adds a category at the all-other-categories value, in the shared order", async () => {
    render(<PricingRules initial={view} />);
    await userEvent.clear(field("All other categories"));
    await userEvent.type(field("All other categories"), "1.2");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Another category" }), "soft_drinks");
    expect(field("Soft drinks")).toHaveValue("1.2");
    const labels = screen.getAllByRole("button", { name: /^Remove / }).map((b) => b.getAttribute("aria-label"));
    expect(labels).toEqual(["Remove Soft drinks", "Remove Energy drinks", "Remove Beer", "Remove Betting"]);
    const options = screen.getAllByRole("option").map((o) => o.getAttribute("value"));
    expect(options).not.toContain("soft_drinks");
  });

  it.each(["0", "", "11"])("disables Save with a message for %j, sending nothing", async (value) => {
    render(<PricingRules initial={view} />);
    await userEvent.clear(field("Betting"));
    if (value) await userEvent.type(field("Betting"), value);
    expect(screen.getByText("Multipliers go from 0.01 to 10.")).toBeInTheDocument();
    expect(field("Betting")).toHaveAttribute("aria-invalid", "true");
    expect(saveButton()).toBeDisabled();
    await userEvent.click(saveButton());
    expect(put).not.toHaveBeenCalled();
  });

  it("shows the backend's 422 detail and keeps the draft", async () => {
    answer = () => fail(422, "Unknown category: casino");
    render(<PricingRules initial={view} />);
    await userEvent.clear(field("Betting"));
    await userEvent.type(field("Betting"), "3");
    await userEvent.click(saveButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown category: casino");
    expect(field("Betting")).toHaveValue("3");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("sends one save while the first is pending", async () => {
    answer = () => new Promise(() => {});
    render(<PricingRules initial={view} />);
    await userEvent.click(saveButton());
    expect(screen.getByRole("button", { name: /Saving/ })).toBeDisabled();
    await userEvent.click(saveButton());
    expect(put).toHaveBeenCalledTimes(1);
  });
});
