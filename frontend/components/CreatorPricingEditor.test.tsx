import { Activity } from "react";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CreatorPricing } from "@/lib/creator-pricing";
import type { CreatorSummary } from "@/lib/creators";

const post = vi.fn();
const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    POST: (...args: unknown[]) => post(...args),
    PATCH: (...args: unknown[]) => patch(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { CreatorPricingEditor, PREVIEW_DELAY_MS } from "./CreatorPricingEditor";

const INNA: CreatorSummary = {
  id: 3,
  name: "INNA",
  is_roster: true,
  handles: {},
  index_status: "ready",
  paid_exposures_count: 0,
  active_cooldowns_count: 0,
  is_premium: true,
  base_fee_eur: 25000,
  default_cpm_eur: null,
  refused_categories: [],
  category_factors: {},
  platforms: [],
};

function pricing(betting: Partial<CreatorPricing["listed"][number]> = {}): CreatorPricing {
  return {
    mode: "premium",
    base_eur: 25000,
    cpm_eur: null,
    tier_cpm_eur: 14,
    other_factor: 1,
    partner_factor: 0.9,
    listed: [
      { category: "energy_drinks", default_factor: 1.15, own_factor: null, refused: false, price_eur: 28750 },
      { category: "beer", default_factor: 1.4, own_factor: null, refused: false, price_eur: 35000 },
      { category: "betting", default_factor: 1.8, own_factor: null, refused: false, price_eur: 45000, ...betting },
    ],
    categories: ["energy_drinks", "beer", "betting", "cars"],
  };
}

const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });

let user: ReturnType<typeof userEvent.setup>;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

const flush = () =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(PREVIEW_DELAY_MS);
  });

const rule = (label: string) => screen.getByRole("combobox", { name: `Rule for ${label}` });
const own = (label: string) => screen.getByRole("textbox", { name: `Own multiplier for ${label}` });
const row = (label: string) => screen.getByRole("rowheader", { name: label }).closest("tr") as HTMLElement;

async function typeOwn(label: string, value: string) {
  await user.clear(own(label));
  await user.type(own(label), value);
}

function renderEditor(onSaved = vi.fn()) {
  render(<CreatorPricingEditor creator={INNA} initial={pricing()} onSaved={onSaved} />);
  return onSaved;
}

describe("CreatorPricingEditor", () => {
  it("lists the categories with a rule and their prices", () => {
    renderEditor();
    expect(screen.getAllByRole("rowheader").map((h) => h.textContent)).toEqual([
      "Energy drinks",
      "Beer",
      "Betting",
    ]);
    expect(within(row("Beer")).getByText("€35,000.00")).toBeInTheDocument();
    expect(rule("Beer")).toHaveValue("default");
    expect(screen.getByRole("textbox", { name: "Base fee (€)" })).toHaveValue("25000");
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it("names the organization's default factor in each rule's select", () => {
    renderEditor();
    const select = rule("Beer") as HTMLSelectElement;
    expect(select.selectedOptions[0]).toHaveTextContent("Default (× 1.4)");
    expect([...select.options].map((o) => o.value)).toEqual(["default", "own", "never"]);
  });

  it("switches the price basis with v0's segmented control", async () => {
    post.mockResolvedValue(ok(pricing()));
    renderEditor();
    const fee = screen.getByRole("radio", { name: "Fixed base fee" });
    const cpm = screen.getByRole("radio", { name: "Views × CPM" });
    expect(fee).toHaveAttribute("aria-checked", "true");
    expect(cpm).toHaveAttribute("aria-checked", "false");
    await user.click(cpm);
    expect(cpm).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("textbox", { name: "CPM (€)" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Base fee (€)" })).toBeNull();
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
  });

  it("previews an own multiplier and shows the backend's price", async () => {
    post.mockResolvedValue(ok(pricing({ own_factor: 5, price_eur: 125000 })));
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    expect(own("Betting")).toHaveValue("1.8");
    await typeOwn("Betting", "5");
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    const [path, request] = post.mock.calls[0];
    expect(path).toBe("/api/creators/{creator_id}/pricing/preview");
    expect(request.params).toEqual({ path: { creator_id: 3 } });
    expect(request.body.category_factors).toEqual({ betting: 5 });
    expect(await within(row("Betting")).findByText("€125,000.00")).toBeInTheDocument();
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
  });

  it("leaves a never category out of offers", async () => {
    post.mockResolvedValue(ok(pricing({ refused: true, price_eur: null })));
    renderEditor();
    await user.selectOptions(rule("Betting"), "never");
    expect(within(row("Betting")).getByText("Left out of offers")).toHaveClass("text-muted-foreground");
    await flush();
    expect(post.mock.calls[0][1].body.refused_categories).toEqual(["betting"]);
  });

  it("refuses a multiplier above 10: message, Save disabled, no preview", async () => {
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "11");
    await flush();
    expect(screen.getByText("Multipliers go from 0.01 to 10.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    expect(post).not.toHaveBeenCalled();
  });

  it("refuses an empty or half-typed base fee", async () => {
    renderEditor();
    const fee = screen.getByRole("textbox", { name: "Base fee (€)" });
    await user.clear(fee);
    expect(screen.getByText("Enter a base fee above 0.")).toBeInTheDocument();
    await user.type(fee, "5,");
    expect(screen.getByText("Enter a base fee above 0.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await flush();
    expect(post).not.toHaveBeenCalled();
  });

  it("shows the answer to the latest draft when answers arrive out of order", async () => {
    const answers: ((value: unknown) => void)[] = [];
    post.mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "2");
    await flush();
    await typeOwn("Betting", "3");
    await flush();
    expect(post).toHaveBeenCalledTimes(2);
    expect(post.mock.calls[1][1].body.category_factors).toEqual({ betting: 3 });
    await act(async () => answers[1](ok(pricing({ own_factor: 3, price_eur: 75000 }))));
    await act(async () => answers[0](ok(pricing({ own_factor: 2, price_eur: 50000 }))));
    expect(within(row("Betting")).getByText("€75,000.00")).toBeInTheDocument();
    expect(screen.queryByText("€50,000.00")).toBeNull();
  });

  it("saves with PATCH, then shows the saved line and hides the bar", async () => {
    post.mockResolvedValue(ok(pricing({ own_factor: 5, price_eur: 125000 })));
    const updated = { ...INNA, category_factors: { betting: 5 } };
    patch.mockResolvedValue(ok(updated));
    const onSaved = renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "5");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(patch).toHaveBeenCalledWith("/api/creators/{creator_id}", {
      params: { path: { creator_id: 3 } },
      body: {
        is_premium: true,
        base_fee_eur: 25000,
        default_cpm_eur: null,
        refused_categories: [],
        category_factors: { betting: 5 },
      },
      signal: expect.any(AbortSignal),
    });
    expect(
      await screen.findByText("Saved. The next offer run uses these rules."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    expect(onSaved).toHaveBeenCalledWith(updated);
    expect(refresh).toHaveBeenCalledOnce();
    expect(own("Betting")).toHaveValue("5");
  });

  it("shows the backend's reason when saving fails and keeps the draft", async () => {
    post.mockResolvedValue(ok(pricing()));
    patch.mockResolvedValue({
      error: { detail: "betting cannot be both refused and have its own multiplier" },
      response: new Response(null, { status: 422 }),
    });
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "5");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "betting cannot be both refused and have its own multiplier",
    );
    expect(own("Betting")).toHaveValue("5");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("discards the changes", async () => {
    post.mockResolvedValue(ok(pricing()));
    renderEditor();
    await user.selectOptions(rule("Betting"), "never");
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(rule("Betting")).toHaveValue("default");
    expect(within(row("Betting")).getByText("€45,000.00")).toBeInTheDocument();
    expect(screen.queryByText(/unsaved change/)).toBeNull();
  });

  it("adds a category row without counting it as a change", async () => {
    post.mockResolvedValue(ok(pricing()));
    renderEditor();
    await user.selectOptions(screen.getByRole("combobox", { name: "Another category" }), "cars");
    expect(screen.getByRole("rowheader", { name: "Cars" })).toBeInTheDocument();
    expect(rule("Cars")).toHaveValue("default");
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    await flush();
    expect(post.mock.calls[0][1].body.extra_categories).toEqual([
      "energy_drinks",
      "beer",
      "betting",
      "cars",
    ]);
  });

  it("asks again when an invalid draft is retyped to the same value while a preview is pending", async () => {
    post.mockImplementation(() => new Promise(() => {}));
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "5");
    await flush();
    expect(post).toHaveBeenCalledTimes(1);
    await user.clear(own("Betting"));
    await user.type(own("Betting"), "5");
    await flush();
    expect(post).toHaveBeenCalledTimes(2);
  });

  it("clears the prices while the draft is invalid", async () => {
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "11");
    expect(within(row("Betting")).queryByText("€45,000.00")).toBeNull();
  });

  it("keeps edits made while a save is in flight", async () => {
    post.mockResolvedValue(ok(pricing()));
    let resolve: (v: unknown) => void = () => {};
    patch.mockImplementation(() => new Promise((r) => (resolve = r)));
    renderEditor();
    await user.selectOptions(rule("Betting"), "own");
    await typeOwn("Betting", "5");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await typeOwn("Betting", "7");
    await act(async () => resolve(ok({ ...INNA, category_factors: { betting: 5 } })));
    expect(own("Betting")).toHaveValue("7");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    expect(screen.queryByText("Saved. The next offer run uses these rules.")).toBeNull();
  });

  it("shows a stored rule for an unknown category and lets it be removed", async () => {
    post.mockResolvedValue(ok(pricing()));
    patch.mockResolvedValue(ok(INNA));
    const stale = { ...INNA, category_factors: { spirits: 3 } };
    render(<CreatorPricingEditor creator={stale} initial={pricing()} />);
    expect(screen.getByText("Unknown category")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove rule for Spirits" }));
    expect(screen.queryByText("Unknown category")).toBeNull();
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(patch.mock.calls[0][1].body.category_factors).toEqual({});
  });

  it("aborts a save in flight when it unmounts", async () => {
    post.mockResolvedValue(ok(pricing()));
    patch.mockImplementation(() => new Promise(() => {}));
    const { unmount } = render(<CreatorPricingEditor creator={INNA} initial={pricing()} />);
    await user.selectOptions(rule("Betting"), "never");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const signal = patch.mock.calls[0][1].signal as AbortSignal;
    expect(signal.aborted).toBe(false);
    unmount();
    expect(signal.aborted).toBe(true);
  });

  it("drops a save error when it is hidden and shown again", async () => {
    post.mockResolvedValue(ok(pricing()));
    patch.mockResolvedValue({ error: { detail: "nope" }, response: new Response(null, { status: 422 }) });
    const tree = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <CreatorPricingEditor creator={INNA} initial={pricing()} />
      </Activity>
    );
    const { rerender } = render(tree("visible"));
    await user.selectOptions(rule("Betting"), "never");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nope");
    rerender(tree("hidden"));
    rerender(tree("visible"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("rebuilds from new props after a refresh when there are no unsaved changes", async () => {
    post.mockResolvedValue(ok(pricing()));
    const { rerender } = render(<CreatorPricingEditor creator={INNA} initial={pricing()} />);
    const newer = { ...INNA, category_factors: { betting: 4 } };
    rerender(<CreatorPricingEditor creator={newer} initial={pricing({ own_factor: 4 })} />);
    expect(own("Betting")).toHaveValue("4");
    expect(screen.queryByText(/unsaved change/)).toBeNull();
  });
});
