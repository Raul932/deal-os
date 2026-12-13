import { beforeEach, describe, expect, it } from "vitest";

import {
  PRINT_KEY_PREFIX,
  emailText,
  formText,
  savePrintPayload,
  stripLink,
  takePrintPayload,
  type PrintPayload,
} from "./pitch";

const line = "A · 01.12.2026 · https://x/1";

describe("pitch copy text (#37)", () => {
  it("builds the email from subject, body and evidence with links", () => {
    expect(emailText({ subject: "S", body: "B", evidence: [line] })).toBe(`S\n\nB\n\n${line}`);
  });

  it("leaves no trailing blank lines without evidence", () => {
    expect(emailText({ subject: "S", body: "B", evidence: [] })).toBe("S\n\nB");
  });

  it("builds the contact-form text from the body and the evidence without links", () => {
    const text = formText({ body: "B", evidence: [line] });
    expect(text).toBe("B\n\nA · 01.12.2026");
    expect(text).not.toContain("http");
  });

  it("keeps an evidence line with no link unchanged", () => {
    expect(stripLink("Alpha · 100.000 vizualizări mediane")).toBe("Alpha · 100.000 vizualizări mediane");
    expect(stripLink("Selly · 05.12.2026 · http://example.com/p?id=1")).toBe("Selly · 05.12.2026");
  });
});

describe("the print hand-off (#37)", () => {
  const payload: PrintPayload = {
    brand: "Glovo",
    to: "marketing@glovo.ro",
    subject: "S",
    body: "B",
    evidence: [line],
  };

  beforeEach(() => window.localStorage.clear());

  it("returns the payload once, then null", () => {
    const key = savePrintPayload(payload, window.localStorage);
    expect(window.localStorage.getItem(PRINT_KEY_PREFIX + key)).not.toBeNull();
    expect(takePrintPayload(key, window.localStorage)).toEqual(payload);
    expect(takePrintPayload(key, window.localStorage)).toBeNull();
    expect(window.localStorage.getItem(PRINT_KEY_PREFIX + key)).toBeNull();
  });

  it("returns null for unreadable JSON or a wrong shape", () => {
    window.localStorage.setItem(`${PRINT_KEY_PREFIX}bad`, "{bad");
    expect(takePrintPayload("bad", window.localStorage)).toBeNull();
    window.localStorage.setItem(`${PRINT_KEY_PREFIX}odd`, JSON.stringify({ brand: 1 }));
    expect(takePrintPayload("odd", window.localStorage)).toBeNull();
  });

  it("returns null for an unknown key", () => {
    expect(takePrintPayload("missing", window.localStorage)).toBeNull();
  });
});
