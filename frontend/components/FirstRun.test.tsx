import { render, screen } from "@testing-library/react";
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
  it("opens an existing org: selects it, then reloads the app", async () => {
    render(<FirstRun orgs={ORGS} />);
    await userEvent.click(screen.getByRole("button", { name: "Studio Two" }));
    expect(calls).toEqual(["setOrgId:2", "reload"]);
  });
});
