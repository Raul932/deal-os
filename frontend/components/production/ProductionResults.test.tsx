import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import creators from "../../../contracts/mocks/creators.json";
import entities from "../../../contracts/mocks/entities.json";
import { productionAnalysis } from "@/lib/test/production-analysis";
import type { ProductionAnalysis } from "@/lib/production";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
// The browser client, for the preview's product-image check: it never answers here.
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { GET: vi.fn(() => new Promise(() => {})), POST: vi.fn(), PATCH: vi.fn() },
}));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { ProductionResults } from "./ProductionResults";

const fixture = productionAnalysis;
const roster = creators.filter((c) => c.is_roster);
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

async function renderResults(data: unknown = fixture) {
  get.mockImplementation(async (path: string) =>
    ok(path === "/api/entities" ? entities : path === "/api/creators" ? roster : data),
  );
  render(await ProductionResults({ productionId: 1 }));
}

/** The fixture with its run in another state, and with or without its saved scenes. */
function withRun(run: Partial<ProductionAnalysis["production"]["run"]>, scenes = true): ProductionAnalysis {
  const data = structuredClone(fixture);
  data.production.run = { ...data.production.run, ...run };
  if (!scenes) {
    data.scenes = [];
    data.slots = [];
  }
  return data;
}

function sceneSection(n: number): HTMLElement {
  return screen.getByText(`Scene ${n}`).closest("details")!;
}

describe("ProductionResults", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("fetches production 1 after io()", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementation(async (path: string) => {
      order.push("get");
      return ok(path === "/api/entities" ? entities : path === "/api/creators" ? roster : fixture);
    });
    render(await ProductionResults({ productionId: 1 }));
    expect(order).toEqual(["io", "get", "get", "get"]);
    expect(get).toHaveBeenCalledWith("/api/entities");
    expect(get).toHaveBeenCalledWith("/api/creators", { params: { query: { is_roster: true } } });
    expect(get).toHaveBeenCalledWith("/api/productions/{production_id}", {
      params: { path: { production_id: 1 } },
    });
  });

  it("shows the production and the Budget Recovery Bar from budget_recovery", async () => {
    await renderResults();
    expect(screen.getByRole("heading", { name: "Weekend la mare" })).toBeInTheDocument();
    expect(
      screen.getByText("Budget €250,000 → €60,000 covered by 3 approved slots (24%)"),
    ).toBeInTheDocument();
  });

  it("shows Publish to Vault next to the bar with the approved count", async () => {
    await renderResults();
    const publish = screen.getByRole("button", { name: "Publish to Vault" });
    expect(publish).toBeEnabled();
    await userEvent.click(publish);
    expect(await screen.findByRole("dialog")).toHaveTextContent(
      "Publish 2 approved slots to the Inventory Vault.",
    );
  });

  it("puts every scene in the heading outline, slots one level below", async () => {
    await renderResults();
    const scenes = screen
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent)
      .filter((text) => text !== "Cast");
    expect(scenes).toEqual(fixture.scenes.map((s) => `Scene ${s.scene_number}`));
    expect(screen.getAllByRole("heading", { level: 4 }).length).toBe(8);
  });

  it("flags the unsafe scene and shows no slot in it", async () => {
    await renderResults();
    const scene = sceneSection(5);
    expect(
      within(scene).getByText("Unsafe scene: Drunk driving: no brand placement"),
    ).toBeInTheDocument();
    expect(within(scene).queryAllByRole("article")).toHaveLength(0);
  });

  it("shows the Before / After with the changed words marked", async () => {
    await renderResults();
    const scene = sceneSection(6);
    const beforeAfter = within(scene).getByRole("region", { name: "Before / After" });
    for (const col of ["Original", "Subtle", "Hero"]) {
      expect(within(beforeAfter).getByText(col)).toBeInTheDocument();
    }
    const marks = Array.from(beforeAfter.querySelectorAll("mark")).map((m) => m.textContent);
    expect(marks).toContain("rece");
  });

  it("opens the evidence of a blocked brand", async () => {
    await renderResults();
    const scene = sceneSection(6);
    expect(within(scene).getByText("Blocked: Pepsi")).toBeInTheDocument();
    await userEvent.click(within(scene).getByRole("button", { name: "Evidence" }));
    expect(await screen.findByRole("dialog", { name: "Coca-Cola" })).toBeInTheDocument();
  });

  it("shows a blocked brand without evidence but no Evidence button", async () => {
    const data = structuredClone(fixture);
    data.slots = data.slots.map((s) => ({
      ...s,
      blocked_brands: s.blocked_brands.map((b) => ({ ...b, exposure: null })),
    }));
    await renderResults(data);
    expect(screen.getByText("Blocked: Pepsi")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Evidence" })).toBeNull();
  });

  it("puts one concept preview on each sponsor slot, none on a rejected one", async () => {
    await renderResults();
    const previews = () => screen.getAllByRole("region", { name: "Concept preview" });
    expect(previews()).toHaveLength(fixture.slots.length);
    // Slot 7 (scene 6) already has its Pepsi hero preview: the panel opens on it.
    const scene = sceneSection(6);
    expect(within(scene).getByRole("img", { name: "Pepsi hero concept preview" })).toBeInTheDocument();
    expect(within(scene).getByRole("combobox", { name: "Brand for the preview" })).toHaveValue("Pepsi");

    const data = structuredClone(fixture);
    data.slots[0]!.status = "rejected";
    cleanup();
    await renderResults(data);
    expect(previews()).toHaveLength(fixture.slots.length - 1);
  });

  it("does not show internal slots", async () => {
    await renderResults();
    expect(screen.queryByText("music")).toBeNull();
    expect(screen.queryByText("events")).toBeNull();
  });

  it("shows the load error when the backend fails", async () => {
    get.mockResolvedValue({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await ProductionResults({ productionId: 1 }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("shows the eight steps, not the results, while the first analysis runs", async () => {
    const data = withRun(
      {
        status: "analyzing",
        events: [
          { step: "split_scenes", status: "done", detail: "7 scenes" },
          { step: "detect_opportunities", status: "running", detail: "Batch 1 of 2" },
        ],
      },
      false,
    );
    await renderResults(data);
    expect(screen.getByText("Analyzing. You can leave this page: the results open here when it is done.")).toBeInTheDocument();
    const steps = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(steps).toHaveLength(8);
    expect(steps[0]).toHaveTextContent("Splitting the script into scenes");
    expect(steps[7]).toHaveTextContent("8Saving the slotsWaiting");
    expect(screen.queryByRole("progressbar", { name: "Budget covered" })).toBeNull();
  });

  it("shows the failed step and Run again when the first analysis failed", async () => {
    const data = withRun(
      {
        status: "failed",
        error: "Gemini rate limit: try again in a minute",
        events: [{ step: "split_scenes", status: "error", detail: "Gemini rate limit: try again in a minute" }],
      },
      false,
    );
    await renderResults(data);
    expect(screen.getByText("Gemini rate limit: try again in a minute")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run again" })).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: "Budget covered" })).toBeNull();
  });

  it("keeps the results, locked, while a change re-runs the analysis", async () => {
    await renderResults(withRun({ status: "analyzing" }));
    expect(screen.getByText("Updating prices and sponsors…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish to Vault" })).toBeDisabled();
    for (const approve of screen.getAllByRole("button", { name: "Approve" })) expect(approve).toBeDisabled();
    expect(screen.getByRole("button", { name: "Film" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add a creator with no character" })).toBeDisabled();
  });

  it("puts the cast box between the details and the budget bar", async () => {
    await renderResults();
    const cast = screen.getByRole("heading", { name: "Cast" });
    const bar = screen.getByRole("progressbar");
    expect(cast.compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows a run's warning above the results with Run again", async () => {
    await renderResults(withRun({ status: "ready", error: "Saved, but the safety check failed for scenes 3" }));
    expect(screen.getByText("Saved, but the safety check failed for scenes 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run again" })).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
  });

  it("shows the results with the failure when a re-run failed", async () => {
    await renderResults(withRun({ status: "failed", error: "Gemini returned 500" }));
    expect(screen.getByRole("alert")).toHaveTextContent("The last analysis failed: Gemini returned 500");
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
  });
});
