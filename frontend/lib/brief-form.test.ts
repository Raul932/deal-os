import { describe, expect, it } from "vitest";

import { ApiError, BackendUnreachableError } from "./api";
import {
  addChip,
  briefErrorMessage,
  canRun,
  countryCode,
  creatorsWanted,
  findSponsor,
  formFromOffer,
  formFromParse,
  formFromVault,
  MAX_PDF_BYTES,
  missingToRun,
  objectiveStage,
  parseBody,
  pdfProblem,
  removeChip,
  runRequest,
  sharedCategory,
  withBrand,
  withCategory,
  withCompetitors,
  type Offer,
  type ParsedBrief,
  type Sponsor,
} from "./brief-form";
import fixture from "../../contracts/mocks/offer.json";
import { loadErrorMessage } from "./creators";
import { RunError } from "./sse";

function sponsor(
  id: number,
  brand: string,
  competitors: string[],
  name_variants: string[] = [],
  category = "soft_drinks",
): Sponsor {
  return {
    id,
    brand,
    category,
    competitors,
    adjacent_categories: [],
    cooldown_days: 60,
    budget_tier: "mid",
    is_ecosystem_partner: false,
    name_variants,
    is_roster_sponsor: false,
    roster_paid_posts: 0,
  };
}

const CATALOG: Sponsor[] = [
  sponsor(1, "Pepsi", ["Coca-Cola", "Fanta"], ["PepsiCo"]),
  sponsor(2, "Red", ["Nobody"]),
  sponsor(3, "Red Bull", ["Monster"], [], "energy_drinks"),
  sponsor(4, "Timișoreana", ["Ursus"], [], "beer"),
];

const CATEGORIES = ["soft_drinks", "energy_drinks", "beer", "betting"];

function parsed(overrides: Partial<ParsedBrief> = {}): ParsedBrief {
  return {
    brand: "Pepsi",
    category: "soft_drinks",
    budget_eur: 40000,
    target_age_bands: ["13-17", "18-24"],
    target_countries: ["RO"],
    objectives: ["Launch Pepsi Max Zero"],
    mandatory_messages: ["Zero zahăr"],
    exclusions: ["No soft-drink deal in 60 days"],
    timeline: "January 2027",
    ...overrides,
  };
}

describe("findSponsor", () => {
  it("matches the brand ignoring case", () => {
    expect(findSponsor(CATALOG, "pepsi")?.brand).toBe("Pepsi");
  });
  it("matches a name variant", () => {
    expect(findSponsor(CATALOG, "PEPSICO")?.brand).toBe("Pepsi");
  });
  it("ignores diacritics, comma-below and cedilla alike", () => {
    expect(findSponsor(CATALOG, "timisoreana")?.brand).toBe("Timișoreana");
    expect(findSponsor(CATALOG, "Timişoreana")?.brand).toBe("Timișoreana");
  });
  it("prefers the longest catalog name that opens the brand at a word boundary", () => {
    expect(findSponsor(CATALOG, "Red Bull Zero")?.brand).toBe("Red Bull");
  });
  it("needs a word boundary after the prefix", () => {
    expect(findSponsor(CATALOG, "Redbull")).toBeNull();
  });
  it("returns null for an unknown or blank brand", () => {
    expect(findSponsor(CATALOG, "Fanta")).toBeNull();
    expect(findSponsor(CATALOG, "  ")).toBeNull();
  });
});

describe("foldName like the backend fold", () => {
  it("matches sharp s, final sigma and combining marks the way casefold does", () => {
    const catalog = [sponsor(9, "Straße", ["X"]), sponsor(10, "ΟΔΥΣΣΕΥΣ", ["Y"])];
    expect(findSponsor(catalog, "STRASSE")?.id).toBe(9);
    expect(findSponsor(catalog, "Οδυσσευς")?.id).toBe(10);
    expect(findSponsor(catalog, "  TIMISOREANA ")).toBeNull();
    expect(findSponsor(CATALOG, "TIMISOREANA")?.id).toBe(4);
  });
});

describe("formFromParse", () => {
  it("fills competitors from the catalog", () => {
    const form = formFromParse(parsed(), CATALOG);
    expect(form).toEqual({
      brief: parsed(),
      competitors: ["Coca-Cola", "Fanta"],
      competitorSource: "catalog",
      catalogBrand: "Pepsi",
      catalogCooldownDays: 60,
      competitorsEdited: false,
    });
  });
  it("marks a brand the catalog does not know", () => {
    const form = formFromParse(parsed({ brand: "Glovo" }), CATALOG);
    expect(form.competitors).toEqual([]);
    expect(form.competitorSource).toBe("not-in-catalog");
    expect(form.catalogBrand).toBeNull();
    expect(form.catalogCooldownDays).toBeNull();
  });
  it("marks a brief with no brand as not in the catalog", () => {
    expect(formFromParse(parsed({ brand: null }), CATALOG).competitorSource).toBe("not-in-catalog");
  });
  it("marks a failed catalog read", () => {
    const form = formFromParse(parsed(), null);
    expect(form.competitors).toEqual([]);
    expect(form.competitorSource).toBe("catalog-unavailable");
  });
});

describe("withBrand", () => {
  it("refills untouched competitor chips for the new brand", () => {
    const form = withBrand(formFromParse(parsed(), CATALOG), "Red Bull", CATALOG);
    expect(form.brief.brand).toBe("Red Bull");
    expect(form.competitors).toEqual(["Monster"]);
    expect(form.catalogBrand).toBe("Red Bull");
  });
  it("drops the cooldown for a brand outside the catalog", () => {
    const form = withBrand(formFromParse(parsed(), CATALOG), "Glovo", CATALOG);
    expect(form.catalogCooldownDays).toBeNull();
  });
  it("keeps chips the user edited", () => {
    const edited = withCompetitors(formFromParse(parsed(), CATALOG), ["X"]);
    const form = withBrand(edited, "Red Bull", CATALOG);
    expect(form.brief.brand).toBe("Red Bull");
    expect(form.competitors).toEqual(["X"]);
    expect(form.competitorsEdited).toBe(true);
  });
});

describe("formFromVault", () => {
  it("opens a new brief with a brand outside the catalog and the slot's category", () => {
    const form = formFromVault("Bolt Food", "food_delivery", CATALOG);
    expect(form.brief.brand).toBe("Bolt Food");
    expect(form.brief.category).toBe("food_delivery");
    expect(form.brief.budget_eur).toBeNull();
    expect(form.competitorSource).toBe("not-in-catalog");
    expect(missingToRun(form, [...CATEGORIES, "food_delivery"])).toBeNull();
  });
  it("brings a catalog brand's competitors and catalog category", () => {
    const form = formFromVault("Red Bull", "soft_drinks", CATALOG);
    expect(form.competitors).toEqual(["Monster"]);
    expect(form.brief.category).toBe("energy_drinks");
    expect(form.competitorsEdited).toBe(false);
  });
  it("keeps the slot's category when the catalog could not be read", () => {
    const form = formFromVault("Pepsi", "soft_drinks", null);
    expect(form.brief.category).toBe("soft_drinks");
    expect(form.competitorSource).toBe("catalog-unavailable");
    expect(runRequest(form).competitors).toBeNull();
  });
  it("with no brand is the category alone", () => {
    const form = formFromVault("", "food_delivery", CATALOG);
    expect(form.brief.brand).toBeNull();
    expect(missingToRun(form)).toBe("Add a brand to run.");
  });
});

describe("chips", () => {
  it("does not add a duplicate that differs by case or spaces", () => {
    expect(addChip(["Glovo"], " glovo ")).toEqual(["Glovo"]);
  });
  it("does not add a blank chip", () => {
    expect(addChip(["Glovo"], "  ")).toEqual(["Glovo"]);
  });
  it("adds a trimmed chip", () => {
    expect(addChip([], " Bolt Food ")).toEqual(["Bolt Food"]);
  });
  it("removes a chip", () => {
    expect(removeChip(["A", "B"], "A")).toEqual(["B"]);
  });
});

describe("countryCode", () => {
  it("upper-cases a two-letter code", () => {
    expect(countryCode(" ro ")).toBe("RO");
  });
  it("rejects anything else", () => {
    expect(countryCode("ROU")).toBeNull();
    expect(countryCode("r1")).toBeNull();
  });
});

describe("runRequest", () => {
  it("sends the edited brief and the chips", () => {
    let form = formFromParse(parsed(), CATALOG);
    form = withCompetitors(form, ["Coca-Cola", "Bolt Food"]);
    form = {
      ...form,
      brief: {
        ...form.brief,
        budget_eur: null,
        target_age_bands: ["13-17", "18-24", "25-34"],
        target_countries: ["RO", "MD"],
        exclusions: [],
      },
    };
    expect(runRequest(form)).toEqual({
      brief: parsed({
        budget_eur: null,
        target_age_bands: ["13-17", "18-24", "25-34"],
        target_countries: ["RO", "MD"],
        exclusions: [],
      }),
      competitors: ["Coca-Cola", "Bolt Food"],
    });
  });
  it("leaves competitors to the backend's catalog when the read failed and chips are untouched", () => {
    expect(runRequest(formFromParse(parsed(), null)).competitors).toBeNull();
  });
  it("sends the chips once the user edited them after a failed read", () => {
    const form = withCompetitors(formFromParse(parsed(), null), ["Coca-Cola"]);
    expect(runRequest(form).competitors).toEqual(["Coca-Cola"]);
  });
  it("leaves competitors to the backend for a brand the catalog does not know", () => {
    expect(runRequest(formFromParse(parsed({ brand: "Glovo" }), CATALOG)).competitors).toBeNull();
  });
  it("sends an empty list when the user removed every chip", () => {
    const form = withCompetitors(formFromParse(parsed({ brand: "Glovo" }), CATALOG), []);
    expect(runRequest(form).competitors).toEqual([]);
  });
  it("sends the creators wanted, parsed or edited", () => {
    const form = formFromParse(parsed({ creators_wanted: 5 }), CATALOG);
    expect(runRequest(form).brief.creators_wanted).toBe(5);
    const edited = { ...form, brief: { ...form.brief, creators_wanted: creatorsWanted("3") } };
    expect(runRequest(edited).brief.creators_wanted).toBe(3);
    const cleared = { ...form, brief: { ...form.brief, creators_wanted: creatorsWanted("") } };
    expect(runRequest(cleared).brief.creators_wanted).toBeNull();
  });
});

describe("objectiveStage", () => {
  it("reads each of the three stages, and Not set as null", () => {
    expect(objectiveStage("awareness")).toBe("awareness");
    expect(objectiveStage("consideration")).toBe("consideration");
    expect(objectiveStage("conversion")).toBe("conversion");
    expect(objectiveStage("")).toBeNull();
    expect(objectiveStage("loyalty")).toBeNull();
  });
  it("round-trips through runRequest: parsed, changed, cleared", () => {
    const form = formFromParse(parsed({ objective_stage: "awareness" }), CATALOG);
    expect(runRequest(form).brief.objective_stage).toBe("awareness");
    for (const stage of ["awareness", "consideration", "conversion"] as const) {
      const edited = { ...form, brief: { ...form.brief, objective_stage: objectiveStage(stage) } };
      expect(runRequest(edited).brief.objective_stage).toBe(stage);
    }
    const cleared = { ...form, brief: { ...form.brief, objective_stage: objectiveStage("") } };
    expect(runRequest(cleared).brief.objective_stage).toBeNull();
  });
  it("comes back from an offer for Edit brief and run again", () => {
    const offer = fixture as Offer;
    expect(runRequest(formFromOffer(offer)).brief.objective_stage).toBe("awareness");
  });
});

describe("creatorsWanted", () => {
  it("reads a whole number from 1", () => {
    expect(creatorsWanted("5")).toBe(5);
    expect(creatorsWanted(" 12 ")).toBe(12);
    expect(creatorsWanted("4.7")).toBe(4);
  });
  it("is null when empty, zero or not a number: the run picks the best fits", () => {
    expect(creatorsWanted("")).toBeNull();
    expect(creatorsWanted("0")).toBeNull();
    expect(creatorsWanted("-2")).toBeNull();
    expect(creatorsWanted("abc")).toBeNull();
  });
  it("caps at the backend's 50", () => {
    expect(creatorsWanted("80")).toBe(50);
  });
});

describe("catalog category", () => {
  it("a catalog brand arrives with its catalog category, even when the parse found none", () => {
    expect(formFromParse(parsed({ category: null }), CATALOG).brief.category).toBe("soft_drinks");
    expect(formFromParse(parsed({ brand: "Red Bull", category: "soft_drinks" }), CATALOG).brief.category).toBe(
      "energy_drinks",
    );
  });
  it("a brand outside the catalog keeps the parsed category", () => {
    expect(formFromParse(parsed({ brand: "Glovo", category: "food_delivery" }), CATALOG).brief.category).toBe(
      "food_delivery",
    );
    expect(formFromParse(parsed({ brand: "Glovo", category: null }), CATALOG).brief.category).toBeNull();
    expect(formFromParse(parsed({ category: null }), null).brief.category).toBeNull();
  });
  it("a new catalog brand brings its category, edited chips or not", () => {
    expect(withBrand(formFromParse(parsed(), CATALOG), "Timisoreana", CATALOG).brief.category).toBe("beer");
    const edited = withCompetitors(formFromParse(parsed(), CATALOG), ["X"]);
    expect(withBrand(edited, "Red Bull", CATALOG).brief.category).toBe("energy_drinks");
    expect(withBrand(formFromParse(parsed(), CATALOG), "Glovo", CATALOG).brief.category).toBe("soft_drinks");
  });
  it("withCategory sets or clears it", () => {
    const form = formFromParse(parsed(), CATALOG);
    expect(withCategory(form, "betting").brief.category).toBe("betting");
    expect(withCategory(form, null).brief.category).toBeNull();
  });
});

describe("sharedCategory", () => {
  it("matches like the backend: case ignored, spaces and hyphens as underscores", () => {
    expect(sharedCategory("Soft Drinks", CATEGORIES)).toBe("soft_drinks");
    expect(sharedCategory("energy-drinks", CATEGORIES)).toBe("energy_drinks");
    expect(sharedCategory("uncategorized", CATEGORIES)).toBeNull();
    expect(sharedCategory(null, CATEGORIES)).toBeNull();
    expect(sharedCategory("  ", CATEGORIES)).toBeNull();
  });
});

describe("missingToRun", () => {
  it("names what the brief still needs", () => {
    expect(missingToRun(formFromParse(parsed({ brand: null }), CATALOG))).toBe("Add a brand to run.");
    const glovo = formFromParse(parsed({ brand: "Glovo", category: null }), CATALOG);
    expect(missingToRun(glovo)).toBe("Pick a category to run.");
    expect(missingToRun(withCategory(glovo, "  "))).toBe("Pick a category to run.");
    expect(missingToRun(formFromParse(parsed(), CATALOG))).toBeNull();
  });
  it("counts a category outside the shared ones as none once they are loaded", () => {
    const form = formFromParse(parsed({ brand: "Glovo", category: "uncategorized" }), CATALOG);
    expect(missingToRun(form)).toBeNull();
    expect(missingToRun(form, CATEGORIES)).toBe("Pick a category to run.");
    expect(missingToRun(withCategory(form, "beer"), CATEGORIES)).toBeNull();
  });
});

describe("formFromOffer", () => {
  const offer = fixture as Offer;

  it("fills the form from the offer's brief, brand, category and competitors", () => {
    const form = formFromOffer(offer);
    expect(form.brief).toEqual({ ...offer.parsed_brief, brand: offer.brand, category: offer.category });
    expect(form.competitors).toEqual(offer.competitors);
    expect(form.catalogBrand).toBe(offer.brand);
    expect(form.catalogCooldownDays).toBeNull();
    expect(canRun(form)).toBe(true);
  });
  it("runs again with the offer's competitors", () => {
    expect(runRequest(formFromOffer(offer))).toEqual({
      brief: { ...offer.parsed_brief, brand: offer.brand, category: offer.category },
      competitors: offer.competitors,
    });
    const none = formFromOffer({ ...offer, competitors: [] });
    expect(runRequest(none).competitors).toEqual([]);
  });
  it("keeps the offer's competitors while the brand is unchanged", () => {
    const form = formFromOffer(offer);
    expect(form.competitorsEdited).toBe(false);
    expect(withBrand(form, "pepsi", CATALOG).competitors).toEqual(offer.competitors);
  });
  it("a new brand brings its own competitors, not the old brand's", () => {
    const pepsi = formFromOffer({ ...offer, brand: "Pepsi", competitors: ["Coca-Cola"] });
    const coke = withBrand(pepsi, "Coca-Cola", [...CATALOG, sponsor(5, "Coca-Cola", ["Pepsi", "Fanta"])]);
    expect(coke.competitors).toEqual(["Pepsi", "Fanta"]);
    expect(runRequest(coke).competitors).not.toContain("Coca-Cola");
    // Back to the offer's brand: its saved competitors return.
    expect(withBrand(coke, "Pepsi", CATALOG).competitors).toEqual(["Coca-Cola"]);
  });
});

describe("canRun", () => {
  it("needs a brand and a category", () => {
    expect(canRun(formFromParse(parsed({ brand: null }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed({ brand: "" }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed({ brand: "  " }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed({ brand: "Glovo", category: null }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed(), CATALOG))).toBe(true);
  });
});

describe("briefErrorMessage", () => {
  it("shows the backend's detail", () => {
    expect(briefErrorMessage(new ApiError(502, { detail: "Model timed out" }))).toBe("Model timed out");
  });
  it("uses the shared copy for a missing org and an unreachable backend", () => {
    const missingOrg = new ApiError(400, { detail: "X-Org-Id header required" });
    expect(briefErrorMessage(missingOrg)).toBe(loadErrorMessage(missingOrg));
    const down = new BackendUnreachableError(new TypeError("fetch failed"));
    expect(briefErrorMessage(down)).toBe(loadErrorMessage(down));
  });
  it("shows a run error's message", () => {
    expect(briefErrorMessage(new RunError("audit failed"))).toBe("audit failed");
  });
  it("falls back to a generic message", () => {
    expect(briefErrorMessage(new Error("boom"))).toBe("Something went wrong.");
  });
});

describe("pdfProblem", () => {
  it("rejects a file that is not a PDF", () => {
    expect(pdfProblem({ name: "brief.docx", type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", size: 10 })).toBe("Upload a PDF");
  });

  it("accepts a PDF by its name when the type is missing", () => {
    expect(pdfProblem({ name: "BRIEF.PDF", type: "", size: 10 })).toBeNull();
    expect(pdfProblem({ name: "brief", type: "application/pdf", size: 10 })).toBeNull();
  });

  it("rejects a PDF over 10 MB", () => {
    expect(pdfProblem({ name: "brief.pdf", type: "application/pdf", size: MAX_PDF_BYTES + 1 })).toBe("The PDF is over 10 MB");
    expect(pdfProblem({ name: "brief.pdf", type: "application/pdf", size: MAX_PDF_BYTES })).toBeNull();
  });
});

describe("parseBody", () => {
  it("sends the file without blank text", () => {
    const file = new File(["%PDF-1.4"], "brief.pdf", { type: "application/pdf" });
    const body = parseBody("  ", file);
    expect(body.has("text")).toBe(false);
    expect(body.get("file")).toBe(file);
  });

  it("sends the text without a file", () => {
    const body = parseBody("hi", null);
    expect(body.get("text")).toBe("hi");
    expect(body.has("file")).toBe(false);
  });
});

describe("briefErrorMessage on PDF errors", () => {
  it.each([
    [413, "The PDF is over 10 MB"],
    [415, "Upload a PDF"],
    [422, "The PDF has no text layer (is it scanned?)"],
  ])("shows the backend's %i detail", (status, detail) => {
    expect(briefErrorMessage(new ApiError(status, { detail }))).toBe(detail);
  });
});
