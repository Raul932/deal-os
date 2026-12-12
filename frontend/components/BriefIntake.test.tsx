import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import parsedFixture from "../../contracts/mocks/parsed_brief.json";
import type { ParsedBrief, Sponsor } from "@/lib/brief-form";
import { BriefIntake } from "./BriefIntake";

const post = vi.fn();
const get = vi.fn();
const push = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args), GET: (...args: unknown[]) => get(...args) } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const PARSED = parsedFixture as ParsedBrief;
const PEPSI: Sponsor = {
  id: 1,
  brand: "Pepsi",
  category: "soft_drinks",
  competitors: ["Coca-Cola", "Fanta"],
  adjacent_categories: [],
  cooldown_days: 60,
  budget_tier: "high",
  is_ecosystem_partner: false,
  name_variants: [],
};

function ok<T>(data: T) {
  return Promise.resolve({ data, response: new Response(null, { status: 200 }) });
}
function fail(status: number, error: unknown) {
  return Promise.resolve({ error, response: new Response(null, { status }) });
}

beforeEach(() => {
  post.mockImplementation(() => ok(PARSED));
  get.mockImplementation(() => ok([PEPSI]));
});
afterEach(() => vi.clearAllMocks());

async function parse(text = "Pepsi wants Gen Z in Romania") {
  await userEvent.type(screen.getByRole("textbox", { name: "Brief" }), text);
  await userEvent.click(screen.getByRole("button", { name: "Parse" }));
}

describe("BriefIntake: parse and edit", () => {
  it("keeps Parse disabled until there is text", () => {
    render(<BriefIntake />);
    expect(screen.getByRole("button", { name: "Parse" })).toBeDisabled();
  });

  it("parses the pasted text and reads the catalog", async () => {
    render(<BriefIntake />);
    await parse("Pepsi brief");
    expect(post).toHaveBeenCalledWith("/api/briefs/parse", expect.anything());
    const init = post.mock.calls[0][1] as { bodySerializer: () => FormData };
    expect(init.bodySerializer().get("text")).toBe("Pepsi brief");
    expect(get).toHaveBeenCalledWith("/api/sponsors");
  });

  it("fills the form from the parse and the catalog", async () => {
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByRole("textbox", { name: "Brand" })).toHaveValue("Pepsi");
    expect(screen.getByRole("spinbutton", { name: "Budget (€)" })).toHaveValue(40000);
    expect(screen.getByRole("button", { name: "13-17" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "18-24" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "25-34" })).toHaveAttribute("aria-pressed", "false");
    const countries = screen.getByRole("group", { name: "Countries" });
    expect(within(countries).getByText("RO")).toBeInTheDocument();
    const exclusions = screen.getByRole("group", { name: "Exclusions" });
    expect(within(exclusions).getByText(PARSED.exclusions[0])).toBeInTheDocument();
    const competitors = screen.getByRole("group", { name: "Competitors" });
    expect(within(competitors).getByText("Coca-Cola")).toBeInTheDocument();
    expect(within(competitors).getByText("Fanta")).toBeInTheDocument();
    expect(screen.getByText("From your catalog (Pepsi)")).toBeInTheDocument();
  });

  it("still shows the form when the catalog cannot be read", async () => {
    get.mockImplementation(() => fail(500, { detail: "boom" }));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByText("Catalog unavailable: the run will use the catalog")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("Pepsi");
  });

  it("says when the brand is not in the catalog", async () => {
    get.mockImplementation(() => ok([]));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByText("Pepsi is not in your catalog: add competitors")).toBeInTheDocument();
  });

  it("shows the backend's detail when parsing fails", async () => {
    post.mockImplementation(() => fail(502, { detail: "Model timed out" }));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByRole("alert")).toHaveTextContent("Model timed out");
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
  });

  it("leaves the budget empty when cleared, never NaN", async () => {
    render(<BriefIntake />);
    await parse();
    const budget = await screen.findByRole("spinbutton", { name: "Budget (€)" });
    await userEvent.clear(budget);
    expect(budget).toHaveValue(null);
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
  });

  it("replaces the form when parsing again", async () => {
    render(<BriefIntake />);
    await parse();
    await screen.findByRole("textbox", { name: "Brand" });
    await userEvent.click(screen.getByRole("button", { name: "Remove Fanta" }));
    post.mockImplementation(() => ok({ ...PARSED, brand: "Glovo" }));
    await userEvent.click(screen.getByRole("button", { name: "Parse" }));
    expect(await screen.findByDisplayValue("Glovo")).toBeInTheDocument();
    expect(screen.getByText("Glovo is not in your catalog: add competitors")).toBeInTheDocument();
    expect(screen.queryByText("Coca-Cola")).not.toBeInTheDocument();
  });
});
