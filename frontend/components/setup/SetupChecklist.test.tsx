import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import status from "../../../contracts/mocks/setup_status.json";
import { checklistSteps, type SetupStatus } from "@/lib/setup";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("@/lib/org.server", () => ({ getServerOrgId: async () => "1" }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { ChecklistView, SetupChecklist } from "./SetupChecklist";

afterEach(() => vi.clearAllMocks());

const STATUS = status as SetupStatus;
const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

describe("ChecklistView", () => {
  it("counts the done steps and says each step's state in words", () => {
    const steps = checklistSteps({ ...STATUS, sponsors_count: 0, creators_indexing: 1 }, 1);
    render(<ChecklistView steps={steps} canRun />);
    expect(screen.getByRole("heading", { name: /Get set up/ })).toHaveTextContent("2 of 4 done");
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Done");
    expect(items[1]).toHaveTextContent("To do");
    expect(within(items[3]).getByText("1 still indexing")).toBeInTheDocument();
  });

  it("links Run your first brief to the Deal Room once a creator is ready", () => {
    render(<ChecklistView steps={checklistSteps(STATUS, 1)} canRun />);
    expect(screen.getByRole("link", { name: "Run your first brief" })).toHaveAttribute("href", "/deal-room");
    expect(screen.queryByText("Works once a creator is ready")).toBeNull();
  });

  it("still links it before then, with the reason", () => {
    render(<ChecklistView steps={checklistSteps(STATUS, 0)} canRun={false} />);
    expect(screen.getByRole("link", { name: "Run your first brief" })).toHaveAttribute("href", "/deal-room");
    expect(screen.getByText("Works once a creator is ready")).toBeInTheDocument();
  });
});

describe("SetupChecklist", () => {
  it("reads the org's setup status and counts the ready creators", async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve(
        path === "/api/creators"
          ? ok([{ id: 1, name: "A", is_roster: true, handles: {}, index_status: "ready", paid_exposures_count: 0, active_cooldowns_count: 0 }])
          : ok({ ...STATUS, creators_indexing: 0 }),
      ),
    );
    render(await SetupChecklist());
    expect(get).toHaveBeenCalledWith("/api/orgs/{org_id}", { params: { path: { org_id: 1 } } });
    expect(screen.getByRole("heading", { name: /Get set up/ })).toHaveTextContent("4 of 4 done");
    expect(screen.queryByText("Works once a creator is ready")).toBeNull();
  });

  it("shows a load error", async () => {
    get.mockResolvedValue({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await SetupChecklist());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
