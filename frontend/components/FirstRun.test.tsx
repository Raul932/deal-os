import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const calls: string[] = [];
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => calls.push("refresh"), push: vi.fn() }),
}));
vi.mock("@/lib/org", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/org")>()),
  setOrgId: (id: string) => calls.push(`setOrgId:${id}`),
  reloadForOrg: (path?: string) => calls.push(path ? `reload:${path}` : "reload"),
}));

import { FirstRun } from "./FirstRun";

const ORGS = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

describe("FirstRun", () => {
  it("is v0's card: the eyebrow, the heading and the existing organizations", () => {
    render(<FirstRun orgs={ORGS} />);
    expect(screen.getByText("Deal OS")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Create your organization" })).toBeInTheDocument();
    const existing = screen.getByRole("region", { name: "Or open an existing one" });
    expect(within(existing).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Global Records Group",
      "Studio Two",
    ]);
  });

  it("lists no existing organizations when there are none", () => {
    render(<FirstRun orgs={[]} />);
    expect(screen.queryByText("Or open an existing one")).not.toBeInTheDocument();
  });

  it("opens an existing org: selects it, then reloads the app", async () => {
    render(<FirstRun orgs={ORGS} />);
    await userEvent.click(screen.getByRole("button", { name: "Studio Two" }));
    expect(calls).toEqual(["setOrgId:2", "reload"]);
  });
});
