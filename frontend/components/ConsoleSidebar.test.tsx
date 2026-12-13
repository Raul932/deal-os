import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const get = vi.fn();
// The shared orgs call, through the real unwrap: same seam as before (GET /api/orgs).
vi.mock("@/lib/orgs.server", async () => {
  const { unwrap } = await import("@/lib/api");
  return { getServerOrgs: () => unwrap(get("/api/orgs")) };
});
const orgId = vi.fn();
vi.mock("@/lib/org.server", () => ({ getServerOrgId: () => orgId() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("@/lib/production-runs", () => ({
  useProductionRuns: () => ({ analyzing: false }),
}));

import { ConsoleSidebar } from "./ConsoleSidebar";

// The org name also shows (shortened) in the narrow header: read the desktop sidebar.
const sidebar = () => within(screen.getByRole("complementary"));

const orgs = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

describe("ConsoleSidebar", () => {
  beforeEach(() => {
    get.mockResolvedValue({ data: orgs, response: { ok: true, status: 200 } });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows the name of the organization from the cookie", async () => {
    orgId.mockResolvedValue("2");
    render(await ConsoleSidebar());
    expect(get).toHaveBeenCalledWith("/api/orgs");
    expect(sidebar().getByText("Studio Two")).toBeInTheDocument();
  });

  it("draws nothing on first run: the organizations read fine and the cookie matches none", async () => {
    orgId.mockResolvedValue("9");
    render(await ConsoleSidebar());
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
    expect(screen.queryByRole("banner")).not.toBeInTheDocument();
  });

  it("draws nothing on first run with no cookie at all", async () => {
    orgId.mockResolvedValue(null);
    const { container } = render(await ConsoleSidebar());
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps the sidebar when the organizations read fails with 503", async () => {
    orgId.mockResolvedValue("1");
    vi.spyOn(console, "error").mockImplementation(() => {});
    get.mockResolvedValueOnce({ error: { detail: "down" }, response: { ok: false, status: 503 } });
    render(await ConsoleSidebar());
    expect(screen.getByRole("complementary")).toBeInTheDocument();
  });

  it("marks the fetch as request-time IO before calling the backend", async () => {
    orgId.mockResolvedValue("1");
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementationOnce(async () => {
      order.push("get");
      return { data: orgs, response: { ok: true, status: 200 } };
    });
    render(await ConsoleSidebar());
    expect(order).toEqual(["io", "get"]);
  });

  it("falls back to No organization when the backend is unreachable", async () => {
    orgId.mockResolvedValue("1");
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await ConsoleSidebar());
    expect(sidebar().getByText("No organization")).toBeInTheDocument();
  });

  it("falls back to No organization when the backend answers with an error", async () => {
    orgId.mockResolvedValue("1");
    get.mockResolvedValueOnce({ error: { detail: "boom" }, response: { ok: false, status: 500 } });
    render(await ConsoleSidebar());
    expect(sidebar().getByText("No organization")).toBeInTheDocument();
  });

  it("logs the failure it survives", async () => {
    orgId.mockResolvedValue("1");
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    await ConsoleSidebar();
    expect(log).toHaveBeenCalled();
  });

  it("rethrows a 4xx answer from the backend", async () => {
    orgId.mockResolvedValue("1");
    get.mockResolvedValueOnce({
      error: { detail: "forbidden" },
      response: { ok: false, status: 403 },
    });
    await expect(ConsoleSidebar()).rejects.toThrow("Backend error 403");
  });

  it("rethrows an error that is not an API error", async () => {
    orgId.mockResolvedValue("1");
    get.mockRejectedValueOnce(new Error("middleware bug"));
    await expect(ConsoleSidebar()).rejects.toThrow("middleware bug");
  });
});
