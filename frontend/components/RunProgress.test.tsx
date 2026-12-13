import { act, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OFFER_STEPS, type RunEvent } from "@/lib/sse";
import { formatDuration, RunProgress } from "./RunProgress";

const steps: RunEvent[] = [
  { step: "parse_brief", status: "done", detail: "Parsed Pepsi" },
  { step: "expand_competitors", status: "running", detail: "Looking up competitors" },
];

const items = () => within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");

describe("RunProgress", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("lists the steps in arrival order", () => {
    render(<RunProgress steps={steps} />);
    const rows = items();
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Brief");
    expect(rows[1]).toHaveTextContent("Competitors");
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
    const [done, running] = items();
    expect(done).toHaveTextContent("Done · 1.2 s");
    // Still running: no duration yet, even if one is known.
    expect(running).not.toHaveTextContent("0.8 s");
  });

  it("shows a done step with its status word and detail", () => {
    render(<RunProgress steps={steps} />);
    const [done] = items();
    expect(done).toHaveTextContent("Done");
    expect(done).toHaveTextContent("Parsed Pepsi");
  });

  it("shows a running step with a spinner", () => {
    render(<RunProgress steps={steps} />);
    const running = items()[1];
    expect(running).toHaveTextContent("Running");
    expect(within(running).getByTestId("step-spinner")).toBeInTheDocument();
  });

  it("shows a failed step with its error detail in red", () => {
    render(<RunProgress steps={[{ step: "audit_exposures", status: "error", detail: "Database locked" }]} />);
    const item = screen.getByRole("listitem");
    expect(item).toHaveTextContent("Failed");
    expect(screen.getByText("Database locked")).toHaveClass("text-block");
  });

  it("announces updates politely", () => {
    render(<RunProgress steps={steps} />);
    expect(screen.getByRole("list").closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
  });

  it("renders nothing without steps", () => {
    const { container } = render(<RunProgress steps={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows every step of a known run from the start, the unstarted ones waiting with their number", () => {
    render(<RunProgress steps={[{ step: "parse_brief", status: "running", detail: "" }]} order={OFFER_STEPS} />);
    const rows = items();
    expect(rows).toHaveLength(10);
    expect(rows.filter((li) => li.textContent?.includes("Waiting"))).toHaveLength(9);
    expect(rows[1]).toHaveTextContent(/^2Competitors/);
    expect(rows[9]).toHaveTextContent(/^10Saved/);
  });

  it("shows the given order, with the given labels, and steps outside it after the others", () => {
    render(
      <RunProgress
        steps={[{ step: "extra_step", status: "running", detail: "" }]}
        order={["a", "b"]}
        label={(step) => step.toUpperCase()}
      />,
    );
    expect(items().map((li) => li.textContent)).toEqual([
      "1AWaiting",
      "2BWaiting",
      expect.stringContaining("EXTRA_STEP"),
    ]);
  });

  it("spins every step that runs at once, and counts none of them as done", () => {
    render(
      <RunProgress
        steps={[
          { step: "match_creators", status: "running", detail: "" },
          { step: "audit_exposures", status: "running", detail: "" },
        ]}
      />,
    );
    expect(screen.getAllByTestId("step-spinner")).toHaveLength(2);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
  });

  it("fills the bar by the share of steps done", () => {
    render(
      <RunProgress
        steps={[
          { step: "a", status: "done", detail: "" },
          { step: "b", status: "running", detail: "" },
        ]}
        order={["a", "b", "c"]}
      />,
    );
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "33");
  });

  it("times a running step live, then shows how long it took", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "performance", "Date"] });
    const running: RunEvent = { step: "parse_brief", status: "running", detail: "" };
    const { rerender } = render(<RunProgress steps={[running]} />);
    act(() => {
      vi.advanceTimersByTime(2300);
    });
    expect(screen.getByRole("listitem")).toHaveTextContent("Running · 2.3 s");
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    rerender(<RunProgress steps={[{ ...running, status: "done" }]} />);
    expect(screen.getByRole("listitem")).toHaveTextContent("Done · 3.3 s");
  });

  it("shows only the words when not timed", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "performance", "Date"] });
    render(
      <RunProgress
        steps={[
          { step: "a", status: "done", detail: "" },
          { step: "b", status: "running", detail: "" },
        ]}
        timed={false}
      />,
    );
    act(() => {
      vi.advanceTimersByTime(2300);
    });
    const [done, running] = items();
    expect(done).toHaveTextContent(/Done$/);
    expect(running).toHaveTextContent(/Running$/);
  });
});
