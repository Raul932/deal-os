import { describe, expect, it } from "vitest";
import { checkScriptFile, MAX_SCRIPT_BYTES } from "./script-intake";

const file = (name: string, type = "", size = 100) => ({ name, type, size });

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
