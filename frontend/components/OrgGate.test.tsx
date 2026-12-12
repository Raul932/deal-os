import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendUnreachableError } from "@/lib/api";

const orgId = vi.fn();
vi.mock("@/lib/org.server", () => ({ getServerOrgId: () => orgId() }));
const orgs = vi.fn();
vi.mock("@/lib/orgs.server", () => ({ getServerOrgs: () => orgs() }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }) }));

import { OrgGate } from "./OrgGate";

const ORGS = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

afterEach(() => vi.clearAllMocks());

async function gate() {
  render(await OrgGate({ children: <p>workspace</p> }));
}
const firstRun = () => screen.queryByRole("heading", { name: "Create your organization" });

describe("OrgGate", () => {
  it("shows the workspace when the cookie names an existing org", async () => {
    orgId.mockResolvedValue("1");
    orgs.mockResolvedValue(ORGS);
    await gate();
    expect(screen.getByText("workspace")).toBeInTheDocument();
    expect(firstRun()).toBeNull();
  });

  it("shows the first run with the existing orgs when no org is selected", async () => {
    orgId.mockResolvedValue(null);
    orgs.mockResolvedValue(ORGS.slice(0, 1));
    await gate();
    expect(firstRun()).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Global Records Group" })).toBeInTheDocument();
    expect(screen.queryByText("workspace")).toBeNull();
  });

  it("shows the first run for a stale cookie", async () => {
    orgId.mockResolvedValue("9");
    orgs.mockResolvedValue(ORGS);
    await gate();
    expect(firstRun()).toBeInTheDocument();
  });

  it("leaves out the existing-org list when there are none", async () => {
    orgId.mockResolvedValue(null);
    orgs.mockResolvedValue([]);
    await gate();
    expect(firstRun()).toBeInTheDocument();
    expect(screen.queryByText("Or open an existing one")).toBeNull();
  });

  it("shows a load error, not the create form, when the backend is down", async () => {
    orgId.mockResolvedValue(null);
    orgs.mockRejectedValue(new BackendUnreachableError(new TypeError("fetch failed")));
    await gate();
    expect(screen.getByRole("alert")).toHaveTextContent("Can't reach the backend");
    expect(firstRun()).toBeNull();
  });

  it("marks the request as IO before reading the orgs", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    orgId.mockResolvedValue("1");
    orgs.mockImplementation(async () => {
      order.push("orgs");
      return ORGS;
    });
    await gate();
    expect(order).toEqual(["io", "orgs"]);
  });
});
