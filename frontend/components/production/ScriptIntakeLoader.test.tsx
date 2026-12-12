import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import creatorsFixture from "../../../contracts/mocks/creators.json";
import entitiesFixture from "../../../contracts/mocks/entities.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
const intake = vi.fn();
vi.mock("./ScriptIntake", () => ({
  ScriptIntake: (props: unknown) => {
    intake(props);
    return <p>intake</p>;
  },
}));

import { ScriptIntakeLoader } from "./ScriptIntakeLoader";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

describe("ScriptIntakeLoader", () => {
  beforeEach(() => {
    get.mockReset();
    intake.mockReset();
  });

  it("loads own brands and roster creators", async () => {
    const roster = creatorsFixture.filter((c) => c.is_roster);
    get.mockImplementation(async (path: string) => ok(path === "/api/entities" ? entitiesFixture : roster));
    render(await ScriptIntakeLoader());

    expect(get).toHaveBeenCalledWith("/api/entities");
    expect(get).toHaveBeenCalledWith("/api/creators", { params: { query: { is_roster: true } } });
    expect(intake).toHaveBeenCalledWith({ entities: entitiesFixture, roster });
  });

  it("shows the load error when the backend fails", async () => {
    get.mockRejectedValue(new TypeError("fetch failed"));
    render(await ScriptIntakeLoader());
    expect(screen.queryByText("intake")).toBeNull();
    expect(screen.getByText(/backend/i)).toBeInTheDocument();
  });
});
