import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../contracts/mocks/productions.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
const list = vi.fn();
vi.mock("./ScriptList", () => ({
  ScriptList: (props: unknown) => {
    list(props);
    return <p>scripts</p>;
  },
}));

import { ScriptListLoader } from "./ScriptListLoader";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });

describe("ScriptListLoader", () => {
  beforeEach(() => {
    get.mockReset();
    list.mockReset();
  });

  it("hands the organization's scripts to the list", async () => {
    get.mockResolvedValue(ok(fixture));
    render(await ScriptListLoader());
    expect(get).toHaveBeenCalledWith("/api/productions");
    expect(list).toHaveBeenCalledWith({ initial: fixture });
  });

  it("shows the load error when the backend fails", async () => {
    get.mockRejectedValue(new TypeError("fetch failed"));
    render(await ScriptListLoader());
    expect(screen.queryByText("scripts")).toBeNull();
    expect(screen.getByText(/backend/i)).toBeInTheDocument();
  });
});
