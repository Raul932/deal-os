import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import entitiesFixture from "../../../contracts/mocks/entities.json";
import raw from "../../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis } from "@/lib/production";
import type { Entity } from "@/lib/setup";

const patch = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
const refreshRuns = vi.fn(async () => {});
vi.mock("@/lib/production-runs", () => ({ useProductionRuns: () => ({ refresh: refreshRuns }) }));

import { ProductionHeader } from "./ProductionHeader";

type Production = ProductionAnalysis["production"];
const production = (raw as ProductionAnalysis).production;
const entities = entitiesFixture as Entity[];
const saved = () => Promise.resolve({ data: {}, response: new Response(null, { status: 200 }) });

function body(call = 0) {
  return (patch.mock.calls[call]![1] as { body: unknown }).body;
}

function renderHeader(changes: Partial<Production> = {}, locked = false) {
  render(<ProductionHeader production={{ ...production, ...changes }} entities={entities} locked={locked} />);
}

beforeEach(() => {
  patch.mockReset();
  patch.mockImplementation(saved);
  refresh.mockClear();
  refreshRuns.mockClear();
});

describe("ProductionHeader", () => {
  it("renames with Enter, then reads the page again", async () => {
    renderHeader();
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    const input = screen.getByRole("textbox", { name: "Title" });
    await userEvent.clear(input);
    await userEvent.type(input, "Weekend la munte{Enter}");
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(body()).toEqual({ title: "Weekend la munte" });
    expect(screen.queryByRole("textbox", { name: "Title" })).toBeNull();
  });

  it("Escape cancels a rename", async () => {
    renderHeader();
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "x{Escape}");
    expect(screen.getByRole("heading", { name: production.title })).toBeInTheDocument();
    expect(patch).not.toHaveBeenCalled();
  });

  it("changes the type, which re-runs the analysis", async () => {
    renderHeader();
    await userEvent.click(screen.getByRole("button", { name: "Film" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "YouTube show" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(body()).toEqual({ type: "youtube_show" });
    expect(refreshRuns).toHaveBeenCalledOnce();
  });

  it("reads 'Type' while the type is pending, with the note that it was read from the script", () => {
    renderHeader({ type_source: "pending" });
    expect(screen.getByRole("button", { name: "Type" })).toBeInTheDocument();
    expect(screen.getByText(/^Read from the script\./)).toBeInTheDocument();
  });

  it("shows no note once the details are the user's", () => {
    renderHeader({ type_source: "user" });
    expect(screen.queryByText(/^Read from the script\./)).toBeNull();
  });

  it("sets and clears who makes it", async () => {
    const other = entities.find((e) => e.id !== production.entity_id)!;
    renderHeader();
    const maker = entities.find((e) => e.id === production.entity_id)!;
    await userEvent.click(screen.getByRole("button", { name: `Made by ${maker.name}` }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: other.name }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    expect(body()).toEqual({ entity_id: other.id });
    await userEvent.click(screen.getByRole("button", { name: `Made by ${maker.name}` }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "No one" }));
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(2));
    expect(body(1)).toEqual({ entity_id: null });
  });

  it("reads 'Made by…' when nobody is set", () => {
    renderHeader({ entity_id: null, entity_name: null });
    expect(screen.getByRole("button", { name: "Made by…" })).toBeInTheDocument();
  });

  it("locks the type while the analysis runs", () => {
    renderHeader({}, true);
    expect(screen.getByRole("button", { name: "Film" })).toBeDisabled();
  });

  it("shows why a change was refused", async () => {
    patch.mockResolvedValue({
      error: { detail: "The analysis of this script is still running" },
      response: new Response(null, { status: 409 }),
    });
    renderHeader();
    await userEvent.click(screen.getByRole("button", { name: "Film" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "Music video" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The analysis of this script is still running");
  });
});
