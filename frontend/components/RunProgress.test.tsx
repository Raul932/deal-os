import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { RunEvent } from "@/lib/sse";
import { formatDuration, RunProgress } from "./RunProgress";

const steps: RunEvent[] = [
  { step: "parse_brief", status: "done", detail: "Parsed Pepsi" },
  { step: "expand_competitors", status: "running", detail: "Looking up competitors" },
];

describe("RunProgress", () => {
  it("lists the steps in arrival order", () => {
    render(<RunProgress steps={steps} />);
    const items = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Brief");
    expect(items[1]).toHaveTextContent("Competitors");
  });

  it("names the steps plainly", () => {
    render(<RunProgress steps={[{ step: "audit_exposures", status: "running", detail: "" }]} />);
    expect(screen.getByRole("listitem")).toHaveTextContent("Brand safety");
  });

  it("formats durations, a cached step as under a tenth of a second", () => {
    expect(formatDuration(1200)).toBe("1.2 s");
    expect(formatDuration(100)).toBe("0.1 s");
    expect(formatDuration(31_049)).toBe("31.0 s");
    expect(formatDuration(40)).toBe("< 0.1 s");
    expect(formatDuration(0)).toBe("< 0.1 s");
  });

  it("shows how long a done step took", () => {
    render(<RunProgress steps={steps} durations={{ parse_brief: 1200, expand_competitors: 800 }} />);
    const [done, running] = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(done).toHaveTextContent("Done · 1.2 s");
    // Still running: no duration yet, even if one is known.
    expect(running).not.toHaveTextContent("0.8 s");
  });

  it("shows a done step with its status word and detail", () => {
    render(<RunProgress steps={steps} />);
    const [done] = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(done).toHaveTextContent("Done");
    expect(done).toHaveTextContent("Parsed Pepsi");
  });

  it("shows a running step with a spinner", () => {
    render(<RunProgress steps={steps} />);
    const running = within(screen.getByRole("list")).getAllByRole("listitem")[1];
    expect(running).toHaveTextContent("Running");
    expect(within(running).getByTestId("step-spinner")).toBeInTheDocument();
  });

  it("shows a failed step with its error detail", () => {
    render(<RunProgress steps={[{ step: "audit_exposures", status: "error", detail: "Database locked" }]} />);
    const item = screen.getByRole("listitem");
    expect(item).toHaveTextContent("Failed");
    expect(item).toHaveTextContent("Database locked");
  });

  it("announces updates politely", () => {
    render(<RunProgress steps={steps} />);
    expect(screen.getByRole("list").closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
  });

  it("renders nothing without steps", () => {
    const { container } = render(<RunProgress steps={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("greys the steps not started yet, after the started ones, with the given labels", () => {
    render(
      <RunProgress steps={steps} waiting={["save_slots"]} label={(step) => step.toUpperCase()} />,
    );
    const items = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("PARSE_BRIEF"),
      expect.stringContaining("EXPAND_COMPETITORS"),
      "SAVE_SLOTSWaiting",
    ]);
  });
});
