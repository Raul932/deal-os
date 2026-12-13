import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import opportunities from "../../../contracts/mocks/opportunities.json";
import { formatPoints, sortedParts, type Opportunity, type ScorePart } from "@/lib/radar";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

import { OpportunityCard } from "./OpportunityCard";

const wolt = opportunities[0] as Opportunity;

function renderCard(o: Opportunity) {
  render(
    <ul>
      <OpportunityCard opportunity={o} />
    </ul>,
  );
}

describe("OpportunityCard score parts (#158)", () => {
  it("shows a collapsed Why button with the score", () => {
    renderCard(wolt);
    const why = screen.getByRole("button", { name: "Why 86%" });
    expect(why).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Score parts" })).not.toBeInTheDocument();
  });

  it("opens the parts, largest first", async () => {
    renderCard(wolt);
    const why = screen.getByRole("button", { name: "Why 86%" });
    await userEvent.click(why);
    expect(why).toHaveAttribute("aria-expanded", "true");
    const items = within(screen.getByRole("list", { name: "Score parts" })).getAllByRole("listitem");
    expect(items).toHaveLength(6);
    expect(items.map((li) => li.textContent)).toEqual([
      "Paid posts+16",
      "Recency+15",
      "Creators+15",
      "Views+15",
      "Budget tier+15",
      "Contact found (at scan time)+10",
    ]);
  });

  it("marks estimated views", async () => {
    const parts = (wolt.score_parts ?? []).map((p) =>
      p.key === "views" ? { ...p, estimated: true } : p,
    );
    renderCard({ ...wolt, score_parts: parts });
    await userEvent.click(screen.getByRole("button", { name: "Why 86%" }));
    const views = within(screen.getByRole("list", { name: "Score parts" }))
      .getAllByRole("listitem")
      .find((li) => li.textContent?.startsWith("Views"));
    expect(views).toHaveTextContent("(estimate)");
  });

  it("shows unknown views as unknown, not +0", async () => {
    const parts = (wolt.score_parts ?? []).map((p) =>
      p.key === "views" ? { ...p, value: 0, points: 0, unknown: true } : p,
    );
    renderCard({ ...wolt, score_parts: parts });
    await userEvent.click(screen.getByRole("button", { name: "Why 86%" }));
    const views = within(screen.getByRole("list", { name: "Score parts" }))
      .getAllByRole("listitem")
      .find((li) => li.textContent?.startsWith("Views"));
    expect(views).toHaveTextContent("Viewsunknown");
    expect(views).not.toHaveTextContent("+0");
  });

  it("says when the budget is a floor", () => {
    renderCard({ ...wolt, est_budget_eur: 2500, budget_is_floor: true });
    expect(screen.getByText("~€2,500 budget floor (estimate)")).toBeInTheDocument();
  });

  it("shows a plain score for rows saved before the parts existed", () => {
    renderCard({ ...wolt, score_parts: [] });
    expect(screen.getByText("Score 86%")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Why/ })).not.toBeInTheDocument();
  });
});

describe("score part helpers", () => {
  const part = (key: ScorePart["key"], points: number): ScorePart => ({
    key,
    label: key,
    value: points,
    points,
    estimated: false,
    unknown: false,
  });

  it("sorts by points, largest first, keeping ties in order", () => {
    const sorted = sortedParts([part("contact", 0), part("recency", 0.2), part("views", 0.2)]);
    expect(sorted.map((p) => p.key)).toEqual(["recency", "views", "contact"]);
  });

  it("formats points as whole percentage points", () => {
    expect(formatPoints(0.1516)).toBe("+15");
    expect(formatPoints(0)).toBe("+0");
  });
});
