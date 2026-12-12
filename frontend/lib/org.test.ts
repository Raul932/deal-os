import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getOrgId, reloadForOrg, setOrgId } from "./org";

describe("organization cookie", () => {
  beforeEach(() => setOrgId(null));

  it("returns null when no organization is selected", () => {
    expect(getOrgId()).toBeNull();
  });

  it("round-trips an id", () => {
    setOrgId("org_42");
    expect(getOrgId()).toBe("org_42");
  });

  it("round-trips cookie-special characters", () => {
    setOrgId("a; b=c");
    expect(getOrgId()).toBe("a; b=c");
  });

  it("clears the selection", () => {
    setOrgId("org_42");
    setOrgId(null);
    expect(getOrgId()).toBeNull();
  });

  it("ignores other cookies", () => {
    document.cookie = "other=1; path=/";
    setOrgId("x");
    expect(getOrgId()).toBe("x");
  });
});

describe("reloadForOrg", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("reloads the page in place", () => {
    const location = { reload: vi.fn(), assign: vi.fn() };
    vi.stubGlobal("location", location);
    reloadForOrg();
    expect(location.reload).toHaveBeenCalledOnce();
    expect(location.assign).not.toHaveBeenCalled();
  });

  it("loads the given path as a fresh document", () => {
    const location = { reload: vi.fn(), assign: vi.fn() };
    vi.stubGlobal("location", location);
    reloadForOrg("/setup");
    expect(location.assign).toHaveBeenCalledWith("/setup");
    expect(location.reload).not.toHaveBeenCalled();
  });
});
