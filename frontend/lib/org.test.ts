import { beforeEach, describe, expect, it } from "vitest";

import { getOrgId, setOrgId } from "./org";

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
