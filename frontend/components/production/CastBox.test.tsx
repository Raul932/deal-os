import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import creators from "../../../contracts/mocks/creators.json";
import raw from "../../../contracts/mocks/production_analysis.json";
import type { CreatorSummary } from "@/lib/creators";
import type { ProductionAnalysis, Slot } from "@/lib/production";

const patch = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
const refreshRuns = vi.fn(async () => {});
vi.mock("@/lib/production-runs", () => ({ useProductionRuns: () => ({ refresh: refreshRuns }) }));

import { blockedBrands, CAST_EXPLAINER, CastBox, withMember, type CastSuggestion } from "./CastBox";

type Production = ProductionAnalysis["production"];
const fixture = raw as ProductionAnalysis;
const base = creators[0] as CreatorSummary;
const roster: CreatorSummary[] = [
  { ...base, id: 7, name: "Theo Zeciu", median_views_10: 129937 },
  { ...base, id: 8, name: "Selly", median_views_10: 900000 },
  { ...base, id: 9, name: "Mara Stan", median_views_10: 50000 },
];
const theo = { creator_id: 7, name: "Theo Zeciu", character: "ANDA", median_views_10: 129937, reach_uplift_percent: 3.6 };
const characters = [
  { name: "ANDA", slots: 4 },
  { name: "TUDOR", slots: 1 },
];
const saved = () => Promise.resolve({ data: {}, response: new Response(null, { status: 200 }) });

function renderBox({
  cast = [],
  suggestions = [],
  slots = [],
  dismissed = [],
  disabled = false,
}: {
  cast?: Production["cast"];
  suggestions?: CastSuggestion[];
  slots?: Slot[];
  dismissed?: number[];
  disabled?: boolean;
} = {}) {
  const production = { ...fixture.production, id: 4, cast, dismissed_cast: dismissed };
  render(
    <CastBox
      production={production}
      characters={characters}
      suggestions={suggestions}
      slots={slots}
      roster={roster}
      disabled={disabled}
    />,
  );
}

const body = (call = 0) => (patch.mock.calls[call]![1] as { body: unknown }).body;
const rowOf = (character: string) => screen.getByText(character, { selector: "p" }).closest("li") as HTMLElement;

beforeEach(() => {
  patch.mockReset();
  patch.mockImplementation(saved);
  refresh.mockClear();
  refreshRuns.mockClear();
});

describe("CastBox", () => {
  it("lists each character with its slots and the explainer while the cast is empty", () => {
    renderBox();
    expect(within(rowOf("ANDA")).getByText("4 slots")).toBeInTheDocument();
    expect(within(rowOf("TUDOR")).getByText("1 slot")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose who plays ANDA" })).toBeInTheDocument();
    expect(screen.getByText(CAST_EXPLAINER)).toBeInTheDocument();
  });

  it("casts a creator for a character, then re-reads the page and the runs", async () => {
    renderBox();
    await userEvent.click(screen.getByRole("button", { name: "Choose who plays ANDA" }));
    await userEvent.click(screen.getByRole("option", { name: /Theo Zeciu/ }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(patch).toHaveBeenCalledWith("/api/productions/{production_id}", {
      params: { path: { production_id: 4 } },
      body: { cast: [{ creator_id: 7, character: "ANDA" }] },
    });
    expect(refreshRuns).toHaveBeenCalledOnce();
  });

  it("shows a cast member's reach and uplift, and removes them", async () => {
    renderBox({ cast: [theo] });
    expect(within(rowOf("ANDA")).getByText("130K median views, slots +3.6%")).toBeInTheDocument();
    expect(screen.queryByText(CAST_EXPLAINER)).toBeNull();
    await userEvent.click(within(rowOf("ANDA")).getByRole("button", { name: /Theo Zeciu/ }));
    await userEvent.click(screen.getByRole("option", { name: "Remove from cast" }));
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    expect(body()).toEqual({ cast: [] });
  });

  it("a creator holds one row only: casting them elsewhere moves them", async () => {
    renderBox({ cast: [theo] });
    await userEvent.click(screen.getByRole("button", { name: "Choose who plays TUDOR" }));
    await userEvent.click(screen.getByRole("option", { name: /Theo Zeciu/ }));
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    expect(body()).toEqual({ cast: [{ creator_id: 7, character: "TUDOR" }] });
  });

  it("adds a creator with no character, shown in a row of their own", async () => {
    renderBox({ cast: [theo] });
    await userEvent.click(screen.getByRole("button", { name: "Add a creator with no character" }));
    expect(screen.queryByRole("option", { name: /Theo Zeciu/ })).toBeNull();
    await userEvent.click(screen.getByRole("option", { name: /Mara Stan/ }));
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    expect(body()).toEqual({
      cast: [
        { creator_id: 7, character: "ANDA" },
        { creator_id: 9, character: null },
      ],
    });
  });

  it("lists a cast member without a character as a row", () => {
    renderBox({ cast: [{ ...theo, character: null, reach_uplift_percent: 0 }] });
    expect(within(rowOf("No character")).getByText("130K median views")).toBeInTheDocument();
  });

  it("adds a suggestion to the cast, with its character", async () => {
    renderBox({ suggestions: [{ creator_id: 8, name: "Selly", character: "TUDOR" }] });
    expect(screen.getByText("Selly is named in the script. Add to cast as TUDOR?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add Selly" }));
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    expect(body()).toEqual({ cast: [{ creator_id: 8, character: "TUDOR" }] });
  });

  it("dismisses a suggestion, keeping the ones dismissed before", async () => {
    renderBox({ suggestions: [{ creator_id: 8, name: "Selly", character: null }], dismissed: [3] });
    expect(screen.getByText("Selly is named in the script. Add to cast?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Selly" }));
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    expect(body()).toEqual({ dismissed_cast: [3, 8] });
    expect(refreshRuns).not.toHaveBeenCalled();
  });

  it("counts the distinct rival sponsors the cast blocks", () => {
    const slot = (brands: string[]) =>
      ({ ...fixture.slots[0], blocked_brands: brands.map((brand) => ({ brand, reason: "paid deal" })) }) as Slot;
    renderBox({ cast: [theo], slots: [slot(["Glovo", "Bolt Food"]), slot(["Glovo", "Uber Eats"])] });
    expect(
      screen.getByText("3 rival sponsors are now blocked by this cast's recent paid deals: Glovo, Bolt Food, Uber Eats."),
    ).toBeInTheDocument();
  });

  it("locks every control while the analysis runs", () => {
    renderBox({ cast: [theo], suggestions: [{ creator_id: 8, name: "Selly", character: null }], disabled: true });
    expect(screen.getByRole("button", { name: "Choose who plays TUDOR" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add a creator with no character" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add Selly" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Dismiss Selly" })).toBeDisabled();
  });
});

describe("withMember and blockedBrands", () => {
  it("replaces whoever played the character", () => {
    expect(withMember([theo], 8, "anda")).toEqual([{ creator_id: 8, character: "anda" }]);
  });

  it("keeps brands distinct in first-seen order", () => {
    const slots = [{ blocked_brands: [{ brand: "B" }, { brand: "A" }] }, { blocked_brands: [{ brand: "B" }] }] as Slot[];
    expect(blockedBrands(slots)).toEqual(["B", "A"]);
  });
});
