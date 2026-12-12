import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const calls: string[] = [];
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => calls.push("refresh"), push: vi.fn() }),
}));
vi.mock("@/lib/org", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/org")>()),
  setOrgId: (id: string) => calls.push(`setOrgId:${id}`),
  reloadForOrg: (path?: string) => calls.push(path ? `reload:${path}` : "reload"),
}));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: vi.fn() },
}));

import { OrgSwitcher } from "./OrgSwitcher";

const ORGS = [
  { id: 1, name: "Global Records Group", slug: "grg", created_at: "2026-12-01T00:00:00Z" },
  { id: 2, name: "Studio Two", slug: "s2", created_at: "2026-12-01T00:00:00Z" },
];

afterEach(() => {
  calls.length = 0;
});

const trigger = () => screen.getByRole("button", { name: /Switch organization/ });

describe("OrgSwitcher", () => {
  it("shows the current org on the trigger", () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    expect(trigger()).toHaveTextContent("Studio Two");
  });

  it("says No organization when the cookie matches none", () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="9" />);
    expect(trigger()).toHaveTextContent("No organization");
  });

  it("lists every org, the current one checked, and New organization", async () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    await userEvent.click(trigger());
    expect(await screen.findByRole("menuitemradio", { name: "Studio Two" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(screen.getByRole("menuitemradio", { name: "Global Records Group" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(screen.getByRole("menuitem", { name: "New organization" })).toBeInTheDocument();
  });

  it("switches: selects the org, then reloads the app", async () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    await userEvent.click(trigger());
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "Global Records Group" }));
    expect(calls).toEqual(["setOrgId:1", "reload"]);
  });

  it("closes the menu after picking an org", async () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    await userEvent.click(trigger());
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "Global Records Group" }));
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  });

  it("does nothing when the current org is chosen", async () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    await userEvent.click(trigger());
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "Studio Two" }));
    expect(calls).toEqual([]);
  });

  it("opens the create form from New organization", async () => {
    render(<OrgSwitcher orgs={ORGS} currentOrgId="2" />);
    await userEvent.click(trigger());
    await userEvent.click(await screen.findByRole("menuitem", { name: "New organization" }));
    expect(await screen.findByRole("dialog", { name: "New organization" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Organization name" })).toBeInTheDocument();
  });
});
