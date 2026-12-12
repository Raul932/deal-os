import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis } from "@/lib/production";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { ProductionResults } from "./ProductionResults";

const fixture = raw as ProductionAnalysis;
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

async function renderResults(data: unknown = fixture) {
  get.mockResolvedValueOnce(ok(data));
  render(await ProductionResults({ productionId: 1 }));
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
    get.mockImplementationOnce(async () => {
      order.push("get");
      return ok(fixture);
    });
    render(await ProductionResults({ productionId: 1 }));
    expect(order).toEqual(["io", "get"]);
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
    const scenes = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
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

  it("does not show internal slots", async () => {
    await renderResults();
    expect(screen.queryByText("music")).toBeNull();
    expect(screen.queryByText("events")).toBeNull();
  });

  it("shows the load error when the backend fails", async () => {
    get.mockResolvedValueOnce({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await ProductionResults({ productionId: 1 }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
