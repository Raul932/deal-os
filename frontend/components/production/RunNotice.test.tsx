import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../contracts/mocks/productions.json";
import type { ProductionSummary } from "@/lib/script-runs";

let mockPath = "/deal-room";
vi.mock("next/navigation", () => ({ usePathname: () => mockPath }));

const dismiss = vi.fn();
let notices: ProductionSummary[] = [];
vi.mock("@/lib/production-runs", () => ({
  useProductionRuns: () => ({ notices, dismiss }),
}));

import { RunNotice } from "./RunNotice";

const [analyzing, ready, failed] = fixture as ProductionSummary[] as [ProductionSummary, ProductionSummary, ProductionSummary];

beforeEach(() => {
  mockPath = "/deal-room";
  notices = [];
  dismiss.mockClear();
});

describe("RunNotice", () => {
  it("renders nothing without notices", () => {
    const { container } = render(<RunNotice />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says a ready script is ready, with its drafts and an Open link", () => {
    notices = [ready];
    render(<RunNotice />);
    expect(screen.getByRole("status")).toHaveTextContent("Weekend la mare is ready");
    expect(screen.getByText("6 sponsor slots to review")).toBeInTheDocument();
    const open = screen.getByRole("link", { name: "Open" });
    expect(open).toHaveAttribute("href", "/script-to-sponsors/1");
    fireEvent.click(open);
    expect(dismiss).toHaveBeenCalledWith(1);
  });

  it("says a failed script could not be analyzed, with the reason and See why", () => {
    notices = [failed];
    render(<RunNotice />);
    expect(screen.getByText("Drumul spre festival could not be analyzed")).toBeInTheDocument();
    expect(screen.getByText("Gemini rate limit: try again in a minute")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See why" })).toHaveAttribute("href", "/script-to-sponsors/2");
  });

  it("dismisses on the Dismiss button", () => {
    notices = [ready];
    render(<RunNotice />);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(dismiss).toHaveBeenCalledWith(1);
  });

  it("shows at most three, newest on top", () => {
    notices = [1, 2, 3, 4].map((id) => ({ ...ready, id, title: `Script ${id}` }));
    render(<RunNotice />);
    const titles = screen.getAllByText(/^Script \d is ready$/).map((p) => p.textContent);
    expect(titles).toEqual(["Script 4 is ready", "Script 3 is ready", "Script 2 is ready"]);
  });

  it("shows nothing for the production whose results are open, and clears it", () => {
    notices = [{ ...analyzing, status: "ready" }];
    mockPath = `/script-to-sponsors/${analyzing.id}`;
    const { container } = render(<RunNotice />);
    expect(container).toBeEmptyDOMElement();
    expect(dismiss).toHaveBeenCalledWith(analyzing.id);
  });
});
