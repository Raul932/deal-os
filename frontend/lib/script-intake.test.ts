import { describe, expect, it } from "vitest";
import entitiesFixture from "../../contracts/mocks/entities.json";
import {
  canAnalyze,
  checkScriptFile,
  emptyIntake,
  MAX_SCRIPT_BYTES,
  missingFields,
  missingHint,
  nextTitle,
  PRODUCTION_TYPES,
  productionFormData,
  titleFromFileName,
  type IntakeForm,
} from "./script-intake";
import type { Entity } from "./setup";

const ENTITIES = entitiesFixture as Entity[];
const file = (name: string, type = "", size = 100) => ({ name, type, size });

const VALID: IntakeForm = {
  file: new File(["INT. PLAJA"], "weekend.txt", { type: "text/plain" }),
  title: "weekend",
  type: "film",
  entityId: 3,
  budget: 250000,
  castIds: [],
};

describe("PRODUCTION_TYPES", () => {
  it("lists film, YouTube show and music video in that order", () => {
    expect(PRODUCTION_TYPES).toEqual([
      { value: "film", label: "Film" },
      { value: "youtube_show", label: "YouTube show" },
      { value: "music_video", label: "Music video" },
    ]);
  });
});

describe("checkScriptFile", () => {
  it("accepts a PDF and a text file", () => {
    expect(checkScriptFile(file("a.pdf", "application/pdf"))).toBeNull();
    expect(checkScriptFile(file("a.txt", "text/plain"))).toBeNull();
  });

  it("accepts by extension when the type is empty or upper case", () => {
    expect(checkScriptFile(file("Script.TXT", ""))).toBeNull();
    expect(checkScriptFile(file("SCRIPT.PDF", ""))).toBeNull();
  });

  it("refuses other files", () => {
    expect(
      checkScriptFile(
        file("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
      ),
    ).toBe("Use a PDF or a .txt file");
    expect(checkScriptFile(file("a.png", "image/png"))).toBe("Use a PDF or a .txt file");
  });

  it("refuses a script over 10 MB", () => {
    expect(checkScriptFile(file("a.pdf", "application/pdf", MAX_SCRIPT_BYTES + 1))).toBe(
      "The script is over 10 MB",
    );
    expect(checkScriptFile(file("a.pdf", "application/pdf", MAX_SCRIPT_BYTES))).toBeNull();
  });
});

describe("titles", () => {
  it("derives the title from the file name", () => {
    expect(titleFromFileName("weekend_la-mare.v2.pdf")).toBe("weekend la mare.v2");
  });

  it("replaces a blank or derived title, keeps a typed one", () => {
    expect(nextTitle("", null, "b.pdf")).toBe("b");
    expect(nextTitle("a", "a.pdf", "b.pdf")).toBe("b");
    expect(nextTitle("My film", "a.pdf", "b.pdf")).toBe("My film");
  });
});

describe("emptyIntake", () => {
  it("presets the only production company", () => {
    expect(emptyIntake(ENTITIES).entityId).toBe(3);
  });

  it("presets nothing with zero or two production companies", () => {
    expect(emptyIntake([]).entityId).toBeNull();
    expect(
      emptyIntake([...ENTITIES, { id: 9, name: "Other", kind: "production_company" }]).entityId,
    ).toBeNull();
  });
});

describe("validity", () => {
  it("names what is missing, in order", () => {
    expect(missingFields(emptyIntake([]))).toEqual([
      "a script",
      "a title",
      "the type",
      "who makes it",
      "the budget",
    ]);
    expect(missingHint(["a script"])).toBe("Add a script to analyze.");
    expect(missingHint(["a script", "the budget"])).toBe("Add a script and the budget to analyze.");
    expect(missingHint(["a script", "the type", "the budget"])).toBe(
      "Add a script, the type and the budget to analyze.",
    );
  });

  it("treats zero, negative and empty budgets as missing", () => {
    for (const budget of [0, -5, null, Number.NaN]) {
      expect(missingFields({ ...VALID, budget })).toEqual(["the budget"]);
    }
  });

  it("treats a blank title as missing", () => {
    expect(missingFields({ ...VALID, title: "   " })).toEqual(["a title"]);
  });

  it("is ready when everything is set", () => {
    expect(canAnalyze(VALID)).toBe(true);
    expect(canAnalyze({ ...VALID, file: null })).toBe(false);
  });
});

describe("productionFormData", () => {
  it("builds the multipart body", () => {
    const data = productionFormData({ ...VALID, title: "  Weekend la mare ", castIds: [4, 7] });
    expect(data.get("file")).toBe(VALID.file);
    expect(data.get("title")).toBe("Weekend la mare");
    expect(data.get("type")).toBe("film");
    expect(data.get("budget_eur")).toBe("250000");
    expect(data.get("entity_id")).toBe("3");
    expect(JSON.parse(data.get("cast") as string)).toEqual([{ creator_id: 4 }, { creator_id: 7 }]);
  });

  it("sends an empty cast as []", () => {
    expect(productionFormData(VALID).get("cast")).toBe("[]");
  });

  it("refuses an incomplete form", () => {
    expect(() => productionFormData({ ...VALID, type: null })).toThrow();
  });
});
