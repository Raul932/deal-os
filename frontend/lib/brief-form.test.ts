import { describe, expect, it } from "vitest";

import { ApiError, BackendUnreachableError } from "./api";
import {
  addChip,
  briefErrorMessage,
  canRun,
  countryCode,
  findSponsor,
  formFromParse,
  MAX_PDF_BYTES,
  parseBody,
  pdfProblem,
  removeChip,
  runRequest,
  withBrand,
  withCompetitors,
  type ParsedBrief,
  type Sponsor,
} from "./brief-form";
import { loadErrorMessage } from "./creators";
import { RunError } from "./sse";

function sponsor(id: number, brand: string, competitors: string[], name_variants: string[] = []): Sponsor {
  return {
    id,
    brand,
    category: "drinks",
    competitors,
    adjacent_categories: [],
    cooldown_days: 60,
    budget_tier: "mid",
    is_ecosystem_partner: false,
    name_variants,
  };
}

const CATALOG: Sponsor[] = [
  sponsor(1, "Pepsi", ["Coca-Cola", "Fanta"], ["PepsiCo"]),
  sponsor(2, "Red", ["Nobody"]),
  sponsor(3, "Red Bull", ["Monster"]),
  sponsor(4, "Timișoreana", ["Ursus"]),
];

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
      competitorsEdited: false,
    });
  });
  it("marks a brand the catalog does not know", () => {
    const form = formFromParse(parsed({ brand: "Glovo" }), CATALOG);
    expect(form.competitors).toEqual([]);
    expect(form.competitorSource).toBe("not-in-catalog");
    expect(form.catalogBrand).toBeNull();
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
  it("keeps chips the user edited", () => {
    const edited = withCompetitors(formFromParse(parsed(), CATALOG), ["X"]);
    const form = withBrand(edited, "Red Bull", CATALOG);
    expect(form.brief.brand).toBe("Red Bull");
    expect(form.competitors).toEqual(["X"]);
    expect(form.competitorsEdited).toBe(true);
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
});

describe("canRun", () => {
  it("needs a brand", () => {
    expect(canRun(formFromParse(parsed({ brand: null }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed({ brand: "" }), CATALOG))).toBe(false);
    expect(canRun(formFromParse(parsed({ brand: "  " }), CATALOG))).toBe(false);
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
