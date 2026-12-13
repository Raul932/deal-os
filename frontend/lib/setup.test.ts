import { describe, expect, it } from "vitest";
import catalogSuggestions from "../../contracts/mocks/catalog_suggestions.json";
import suggestion from "../../contracts/mocks/sponsor_suggestion.json";
import { ApiError, BackendUnreachableError } from "./api";
import {
  actionErrorMessage,
  approvalBody,
  splitSuggestions,
  suggestionSourceLabel,
  type CatalogSuggestion,
  draftFromSuggestion,
  draftToCreate,
  emptyDraft,
  ENTITY_KINDS,
  parseCooldown,
  resolveOrg,
  activeCount,
  belongsToOptions,
  canRunBrief,
  checklistSteps,
  creatorCreateBody,
  defaultBelongsTo,
  importSummary,
  isActive,
  paidPostsLine,
  type CreatorSummary,
  type Entity,
  type SetupStatus,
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

const SETUP: SetupStatus = {
  organization: orgs[1],
  entities_count: 1,
  sponsors_count: 0,
  creators_count: 2,
  creators_indexing: 1,
};

function creator(id: number, index_status: CreatorSummary["index_status"]): CreatorSummary {
  return {
    id,
    name: `Creator ${id}`,
    is_roster: true,
    handles: {},
    index_status,
    paid_exposures_count: 0,
    active_cooldowns_count: 0,
    is_premium: false,
    refused_categories: [],
    category_factors: {},
    platforms: [],
  };
}

describe("creatorCreateBody", () => {
  it("trims, sets the own brand and omits an empty handle", () => {
    expect(
      creatorCreateBody("  Irina Rimes ", { kind: "brand", entityId: 4 }, " @irinarimes ", ""),
    ).toEqual({ name: "Irina Rimes", is_roster: true, entity_id: 4, youtube_handle: "@irinarimes" });
  });
  it("sends a roster creator without a brand", () => {
    expect(creatorCreateBody("A", { kind: "roster" }, "@a", "")).toEqual({
      name: "A",
      is_roster: true,
      entity_id: null,
      youtube_handle: "@a",
    });
  });
  it("sends a watchlist creator", () => {
    expect(creatorCreateBody("A", { kind: "watchlist" }, "", "@a")).toEqual({
      name: "A",
      is_roster: false,
      tiktok_handle: "@a",
    });
  });
  it("returns null for a blank name or no handle", () => {
    expect(creatorCreateBody("  ", { kind: "roster" }, "@a", "")).toBeNull();
    expect(creatorCreateBody("A", { kind: "roster" }, "  ", "  ")).toBeNull();
  });
});

describe("belongsToOptions", () => {
  const entities: Entity[] = [{ id: 4, name: "Global Records", kind: "label" }];
  it("lists each own brand, then roster without a brand, then watchlist", () => {
    const options = belongsToOptions(entities);
    expect(options.map((o) => o.label)).toEqual(["Global Records", "Roster, no brand", "Market creator"]);
    expect(options[0]).toMatchObject({ value: "brand:4", belongsTo: { kind: "brand", entityId: 4 } });
  });
  it("defaults to the first own brand, else roster", () => {
    expect(defaultBelongsTo(entities)).toBe("brand:4");
    expect(defaultBelongsTo([])).toBe("roster");
  });
});

describe("activeCount", () => {
  it("counts pending and indexing creators", () => {
    const rows = [creator(1, "pending"), creator(2, "indexing"), creator(3, "ready"), creator(4, "failed")];
    expect(activeCount(rows)).toBe(2);
    expect(isActive(rows[2])).toBe(false);
  });
});

describe("importSummary", () => {
  it("keeps zero parts so the whole count shows", () => {
    expect(importSummary({ created: 0, updated: 0, skipped: 3, errors: ["row 2: no handle"] })).toBe(
      "0 added, 0 updated, 3 skipped",
    );
  });
});

describe("checklistSteps", () => {
  it("ticks steps from the counts and notes creators still indexing", () => {
    const steps = checklistSteps(SETUP, 1);
    expect(steps.map((s) => s.label)).toEqual([
      "Add your own brands",
      "Add sponsors",
      "Add creators",
      "Creators indexed",
    ]);
    expect(steps.map((s) => s.done)).toEqual([true, false, true, false]);
    expect(steps[3].note).toBe("1 still indexing");
  });
  it("marks creators indexed when none index and one is ready", () => {
    expect(checklistSteps({ ...SETUP, creators_indexing: 0 }, 1)[3].done).toBe(true);
  });
  it("does not mark creators indexed when every creator failed", () => {
    expect(checklistSteps({ ...SETUP, creators_indexing: 0 }, 0)[3].done).toBe(false);
  });
  it("lets a brief run once a creator is ready", () => {
    expect(canRunBrief(0)).toBe(false);
    expect(canRunBrief(1)).toBe(true);
  });
});

describe("paidPostsLine", () => {
  it("counts the roster's paid posts, or says the sponsor was added by hand", () => {
    expect(paidPostsLine({ roster_paid_posts: 0 })).toBe("Added by hand");
    expect(paidPostsLine({ roster_paid_posts: 1 })).toBe("1 paid post");
    expect(paidPostsLine({ roster_paid_posts: 4 })).toBe("4 paid posts");
    expect(paidPostsLine({ roster_paid_posts: null })).toBe("");
  });
});

describe("catalog suggestions", () => {
  const list = catalogSuggestions as CatalogSuggestion[];
  const [smile, feetz] = list;

  it("splits the ones linked to a Radar campaign from the rest", () => {
    const { linked, rest } = splitSuggestions(list);
    expect(linked.map((s) => s.brand)).toEqual(["Smile Provide", "Feetz & Co"]);
    expect(rest.map((s) => s.brand)).toEqual(["Persil"]);
  });
  it("labels the source", () => {
    expect(suggestionSourceLabel(smile)).toBe("Chrome research");
    expect(suggestionSourceLabel(feetz)).toBe("Model suggestion");
  });
  it("sends only the edits", () => {
    expect(approvalBody(smile, " Smile Provide ", "beauty")).toEqual({});
    expect(approvalBody(smile, "Smile", "beauty")).toEqual({ brand: "Smile" });
    expect(approvalBody(feetz, "Feetz & Co", "fashion")).toEqual({ category: "fashion" });
  });
  it("needs a brand and a category", () => {
    expect(approvalBody(feetz, "Feetz & Co", "")).toBeNull();
    expect(approvalBody(smile, "  ", "beauty")).toBeNull();
  });
});
