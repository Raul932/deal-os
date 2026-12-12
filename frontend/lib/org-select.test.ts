import { afterEach, describe, expect, it, vi } from "vitest";
import { getOrgId, setOrgId } from "./org";
import { selectOrg } from "./org-select";

const orgs = [
  { id: 1, name: "Global Records Group", slug: "global-records", created_at: "2026-12-12" },
  { id: 2, name: "Second Org", slug: "second", created_at: "2026-12-12" },
];

function serveOrgs(list: unknown) {
  return vi.fn(async (input: Request) => {
    expect(new URL(input.url).pathname).toBe("/api/orgs");
    return new Response(JSON.stringify(list), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
}

afterEach(() => setOrgId(null));

describe("selectOrg", () => {
  it("picks the first organization when none is saved, and saves it", async () => {
    const org = await selectOrg(serveOrgs(orgs));
    expect(org?.name).toBe("Global Records Group");
    expect(getOrgId()).toBe("1");
  });

  it("keeps the saved organization", async () => {
    setOrgId("2");
    const org = await selectOrg(serveOrgs(orgs));
    expect(org?.name).toBe("Second Org");
    expect(getOrgId()).toBe("2");
  });

  it("falls back to the first organization when the saved one no longer exists", async () => {
    setOrgId("9");
    const org = await selectOrg(serveOrgs(orgs));
    expect(org?.id).toBe(1);
    expect(getOrgId()).toBe("1");
  });

  it("returns null and clears the saved id when there are no organizations", async () => {
    setOrgId("1");
    expect(await selectOrg(serveOrgs([]))).toBeNull();
    expect(getOrgId()).toBeNull();
  });
});
