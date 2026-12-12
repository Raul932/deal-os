import { describe, expect, it } from "vitest";
import { orgNameFor } from "./org-name";

const orgs = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

describe("orgNameFor", () => {
  it("returns the name of the org matching the cookie id", () => {
    expect(orgNameFor(orgs, "2")).toBe("Studio Two");
  });
  it("returns null when nothing matches or no org is selected", () => {
    expect(orgNameFor(orgs, "9")).toBeNull();
    expect(orgNameFor(orgs, null)).toBeNull();
    expect(orgNameFor([], "1")).toBeNull();
  });
});
