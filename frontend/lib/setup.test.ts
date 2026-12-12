import { describe, expect, it } from "vitest";
import suggestion from "../../contracts/mocks/sponsor_suggestion.json";
import { ApiError, BackendUnreachableError } from "./api";
import {
  actionErrorMessage,
  draftFromSuggestion,
  draftToCreate,
  emptyDraft,
  ENTITY_KINDS,
  parseCooldown,
  resolveOrg,
  type CompetitorExpansion,
  type Organization,
} from "./setup";

const orgs: Organization[] = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];
const SUGGESTION = suggestion as CompetitorExpansion;

describe("resolveOrg", () => {
  it("finds the org named by the cookie", () => {
    expect(resolveOrg(orgs, "2")?.name).toBe("Studio Two");
  });
  it("returns null for an org that no longer exists", () => {
    expect(resolveOrg(orgs, "9")).toBeNull();
  });
  it("returns null with no cookie, never falling back to the first org", () => {
    expect(resolveOrg(orgs, null)).toBeNull();
  });
  it("returns null when there are no orgs", () => {
    expect(resolveOrg([], "1")).toBeNull();
  });
});

describe("ENTITY_KINDS", () => {
  it("labels the four kinds in order", () => {
    expect(ENTITY_KINDS.map((k) => k.label)).toEqual(["Label", "Agency", "Production company", "Event"]);
    expect(ENTITY_KINDS.map((k) => k.value)).toEqual(["label", "agency", "production_company", "event"]);
  });
});

describe("actionErrorMessage", () => {
  it("shows a 409's detail verbatim", () => {
    expect(actionErrorMessage(new ApiError(409, { detail: "Pepsi is already in the catalog" }))).toBe(
      "Pepsi is already in the catalog",
    );
  });
  it("shows a 422's detail verbatim", () => {
    expect(actionErrorMessage(new ApiError(422, { detail: "Unknown category: sodas" }))).toBe(
      "Unknown category: sodas",
    );
  });
  it("shows the reason the model call failed (502, 503)", () => {
    const miss = "This request is not cached in demo mode: re-warm the cache or turn DEMO_MODE off";
    expect(actionErrorMessage(new ApiError(503, { detail: miss }))).toBe(miss);
    expect(actionErrorMessage(new ApiError(502, { detail: "The model did not answer" }))).toBe(
      "The model did not answer",
    );
  });
  it("gives the status for other backend errors", () => {
    expect(actionErrorMessage(new ApiError(500, {}))).toBe("The backend answered with an error (500).");
  });
  it("says when the backend is unreachable", () => {
    expect(actionErrorMessage(new BackendUnreachableError(new TypeError("x")))).toBe(
      "Can't reach the backend. Start it with pnpm dev, then retry.",
    );
  });
  it("falls back for anything else", () => {
    expect(actionErrorMessage(new Error("x"))).toBe("Something went wrong. Try again.");
  });
});

describe("sponsor draft", () => {
  it("copies a suggestion and trims the brand", () => {
    const d = draftFromSuggestion("  Pepsi ", SUGGESTION);
    expect(d.brand).toBe("Pepsi");
    expect(d.category).toBe("soft_drinks");
    expect(d.cooldownDays).toBe(60);
    expect(d.nameVariants).toEqual(["Pepsi", "Pepsi Max", "PepsiCo"]);
  });
  it("starts an empty draft with a 60-day cooldown", () => {
    const d = emptyDraft("Zara");
    expect(d.cooldownDays).toBe(60);
    expect(d.category).toBe("");
    expect(d.competitors).toEqual([]);
  });
  it("refuses a blank category or brand", () => {
    expect(draftToCreate({ ...emptyDraft("Zara"), category: "  " })).toBeNull();
    expect(draftToCreate({ ...emptyDraft(""), category: "fashion" })).toBeNull();
  });
  it("builds the create body in snake_case", () => {
    expect(draftToCreate(draftFromSuggestion("Pepsi", SUGGESTION))).toEqual({
      brand: "Pepsi",
      category: "soft_drinks",
      competitors: ["Coca-Cola", "Fanta", "Dorna"],
      cooldown_days: 60,
      adjacent_categories: ["energy_drinks"],
      name_variants: ["Pepsi", "Pepsi Max", "PepsiCo"],
      budget_tier: "mid",
      is_ecosystem_partner: false,
    });
  });
});

describe("parseCooldown", () => {
  it.each([
    ["60", 60],
    [" 0 ", 0],
    ["365", 365],
    ["366", null],
    ["-1", null],
    ["1.5", null],
    ["", null],
    ["abc", null],
  ])("parses %j as %j", (raw, expected) => {
    expect(parseCooldown(raw)).toBe(expected);
  });
});
