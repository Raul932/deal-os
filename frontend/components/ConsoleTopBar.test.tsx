import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const orgId = vi.fn();
vi.mock("@/lib/org.server", () => ({ getServerOrgId: () => orgId() }));

import { ConsoleTopBar } from "./ConsoleTopBar";

const orgs = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

describe("ConsoleTopBar", () => {
  beforeEach(() => {
    get.mockResolvedValue({ data: orgs, response: { ok: true, status: 200 } });
  });

  it("shows the name of the organization from the cookie", async () => {
    orgId.mockResolvedValue("2");
    render(await ConsoleTopBar());
    expect(get).toHaveBeenCalledWith("/api/orgs");
    expect(screen.getByText("Studio Two")).toBeInTheDocument();
  });

  it("says No organization when the cookie matches none", async () => {
    orgId.mockResolvedValue("9");
    render(await ConsoleTopBar());
    expect(screen.getByText("No organization")).toBeInTheDocument();
  });
});
