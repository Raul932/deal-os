import { describe, expect, it } from "vitest";
import { WORKSPACES, activeWorkspace } from "./workspaces";

describe("WORKSPACES", () => {
  it("lists the workspaces in sidebar order, Setup last", () => {
    expect(WORKSPACES.map((w) => w.href)).toEqual([
      "/deal-room",
      "/radar",
      "/script-to-sponsors",
      "/vault",
      "/creators",
      "/setup",
    ]);
    expect(WORKSPACES.map((w) => w.label)).toEqual([
      "Deal Room",
      "Market Radar",
      "Script-to-Sponsors",
      "Inventory Vault",
      "Creators",
      "Setup",
    ]);
  });
});

describe("activeWorkspace", () => {
  it("matches an exact route", () => {
    expect(activeWorkspace("/radar")).toBe("/radar");
  });
  it("matches Setup", () => {
    expect(activeWorkspace("/setup")).toBe("/setup");
  });
  it("matches a nested route", () => {
    expect(activeWorkspace("/creators/abc")).toBe("/creators");
  });
  it("returns null for the root", () => {
    expect(activeWorkspace("/")).toBeNull();
  });
  it("does not match a route that only shares a prefix", () => {
    expect(activeWorkspace("/radarx")).toBeNull();
  });
  it("keeps the Deal Room lit on an offer", () => {
    expect(activeWorkspace("/offers/12")).toBe("/deal-room");
    expect(activeWorkspace("/offers")).toBe("/deal-room");
    expect(activeWorkspace("/offersx")).toBeNull();
  });
});
