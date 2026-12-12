import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const patch = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { parseBudget } from "./BudgetEditor";
import { BudgetRecoveryBar } from "./BudgetRecoveryBar";

const saved = () => Promise.resolve({ data: {}, response: new Response(null, { status: 200 }) });
const NO_BUDGET = { budget_eur: null, covered_eur: 24000, approved_slots: 1, percent: null };
const BUDGET = { budget_eur: 250000, covered_eur: 45000, approved_slots: 2, percent: 18 };

beforeEach(() => {
  patch.mockReset();
  refresh.mockClear();
});

describe("BudgetRecoveryBar", () => {
  it("shows the backend's budget_recovery exactly, with no arithmetic", () => {
    render(<BudgetRecoveryBar recovery={BUDGET} />);
    expect(
      screen.getByText("Budget €250,000 → €45,000 covered by 2 approved slots (18%)"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Budget covered" })).toHaveAttribute(
      "aria-valuenow",
      "18",
    );
  });

  it("shows the real percent past 100 but never overfills the bar", () => {
    render(
      <BudgetRecoveryBar
        recovery={{ budget_eur: 250000, covered_eur: 300000, approved_slots: 1, percent: 120 }}
      />,
    );
    expect(screen.getByText(/\(120%\)$/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  });

  it("without a budget, says what is covered over an empty bar, with Add budget", () => {
    render(<BudgetRecoveryBar recovery={NO_BUDGET} productionId={4} />);
    expect(screen.getByText("€24,000 covered by 1 approved slot")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
    expect(
      screen.getByText("Add the production budget to see what share the approved slots cover."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add budget" })).toBeInTheDocument();
  });

  it("adds a budget, then reads the page again", async () => {
    patch.mockImplementation(saved);
    render(<BudgetRecoveryBar recovery={NO_BUDGET} productionId={4} />);
    await userEvent.click(screen.getByRole("button", { name: "Add budget" }));
    await userEvent.type(screen.getByLabelText("Production budget (€)"), "250 000{Enter}");
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(patch).toHaveBeenCalledWith("/api/productions/{production_id}", {
      params: { path: { production_id: 4 } },
      body: { budget_eur: 250000 },
    });
    expect(screen.queryByLabelText("Production budget (€)")).toBeNull();
  });

  it("refuses a budget that is not above 0, without a request", async () => {
    render(<BudgetRecoveryBar recovery={NO_BUDGET} productionId={4} />);
    await userEvent.click(screen.getByRole("button", { name: "Add budget" }));
    await userEvent.type(screen.getByLabelText("Production budget (€)"), "0{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a budget above €0");
    expect(patch).not.toHaveBeenCalled();
  });

  it("edits and removes a budget", async () => {
    patch.mockImplementation(saved);
    render(<BudgetRecoveryBar recovery={BUDGET} productionId={4} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit budget" }));
    const input = screen.getByLabelText("Production budget (€)");
    expect(input).toHaveValue("250000");
    await userEvent.clear(input);
    await userEvent.type(input, "300000");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    expect(patch.mock.calls[0][1]).toMatchObject({ body: { budget_eur: 300000 } });

    await userEvent.click(screen.getByRole("button", { name: "Edit budget" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove budget" }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(2));
    expect(patch.mock.calls[1][1]).toMatchObject({ body: { budget_eur: null } });
  });

  it("Escape closes the editor without a request", async () => {
    render(<BudgetRecoveryBar recovery={BUDGET} productionId={4} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit budget" }));
    await userEvent.type(screen.getByLabelText("Production budget (€)"), "{Escape}");
    expect(screen.queryByLabelText("Production budget (€)")).toBeNull();
    expect(patch).not.toHaveBeenCalled();
  });
});

describe("parseBudget", () => {
  it("reads euros, ignoring spaces, commas and the sign", () => {
    expect(parseBudget("€250,000")).toEqual({ ok: true, value: 250000 });
    expect(parseBudget(" 1 500.5 ")).toEqual({ ok: true, value: 1500.5 });
  });

  it("refuses empty, zero, negative and words", () => {
    for (const text of ["", "0", "-5", "lots"]) expect(parseBudget(text).ok).toBe(false);
  });
});
