import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PRINT_KEY_PREFIX, savePrintPayload, type PrintPayload } from "@/lib/pitch";

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));

import { GONE, PitchPrintSheet } from "./PitchPrintSheet";

const payload: PrintPayload = {
  brand: "Glovo",
  to: "marketing@glovo.ro",
  subject: "Glovo × Global Records Group",
  body: "Bună ziua,\n\nPrimul paragraf.\n\nAl doilea paragraf.",
  evidence: ["Antonia · 10.11.2026 · https://example.com/1", "Selly · 05.12.2026 · https://example.com/2"],
};

beforeEach(() => {
  vi.spyOn(window, "print").mockImplementation(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe("PitchPrintSheet (#37)", () => {
  it("renders the stored pitch and removes it from storage", () => {
    const key = savePrintPayload(payload);
    search = new URLSearchParams({ key });
    render(<PitchPrintSheet />);
    expect(screen.getByText("Pitch · Glovo")).toBeInTheDocument();
    expect(screen.getByText("To: marketing@glovo.ro")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: payload.subject })).toBeInTheDocument();
    expect(screen.getByText("Bună ziua,")).toBeInTheDocument();
    expect(screen.getByText("Primul paragraf.")).toBeInTheDocument();
    expect(screen.getByText("Al doilea paragraf.")).toBeInTheDocument();
    const evidence = screen.getByRole("region", { name: "Evidence" });
    expect(within(evidence).getAllByRole("listitem").map((li) => li.textContent)).toEqual(payload.evidence);
    expect(window.localStorage.getItem(PRINT_KEY_PREFIX + key)).toBeNull();
    expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();
  });

  it("says the pitch is gone for an unknown key", () => {
    search = new URLSearchParams({ key: "unknown" });
    render(<PitchPrintSheet />);
    expect(screen.getByRole("alert")).toHaveTextContent(GONE);
    expect(GONE).toBe("This pitch is no longer here. Open it again from DealSeek.");
  });

  it("says the pitch is gone without a key", () => {
    search = new URLSearchParams();
    render(<PitchPrintSheet />);
    expect(screen.getByRole("alert")).toHaveTextContent(GONE);
  });

  it("keeps showing the pitch when React renders it again", () => {
    const key = savePrintPayload(payload);
    search = new URLSearchParams({ key });
    const { rerender } = render(<PitchPrintSheet />);
    rerender(<PitchPrintSheet />);
    expect(screen.getByRole("heading", { level: 1, name: payload.subject })).toBeInTheDocument();
  });
});
