import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const push = vi.fn();
const refresh = vi.fn();
const setOrgId = vi.fn();
const calls: string[] = [];

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args) } };
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: (...a: unknown[]) => {
      calls.push("push");
      push(...a);
    },
    refresh: () => {
      calls.push("refresh");
      refresh();
    },
  }),
}));
vi.mock("@/lib/org", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/org")>()),
  setOrgId: (...a: unknown[]) => {
    calls.push("setOrgId");
    setOrgId(...a);
  },
}));

import { CreateOrgForm } from "./CreateOrgForm";

const ORG = { id: 7, name: "Studio Two", slug: "studio-two", created_at: "2026-12-12T00:00:00Z" };
const created = () => Promise.resolve({ data: ORG, response: new Response(null, { status: 201 }) });

afterEach(() => {
  vi.clearAllMocks();
  calls.length = 0;
});

const field = () => screen.getByRole("textbox", { name: "Organization name" });
const submit = () => screen.getByRole("button", { name: "Create organization" });

describe("CreateOrgForm", () => {
  it("keeps the button disabled for an empty or blank name", async () => {
    render(<CreateOrgForm />);
    expect(submit()).toBeDisabled();
    await userEvent.type(field(), "   ");
    expect(submit()).toBeDisabled();
  });

  it("creates the org, selects it and opens Setup", async () => {
    post.mockImplementation(created);
    const onCreated = vi.fn();
    render(<CreateOrgForm onCreated={onCreated} />);
    await userEvent.type(field(), "  Studio Two ");
    await userEvent.click(submit());
    expect(post).toHaveBeenCalledWith("/api/orgs", { body: { name: "Studio Two" } });
    expect(setOrgId).toHaveBeenCalledWith("7");
    expect(push).toHaveBeenCalledWith("/setup");
    expect(calls).toEqual(["setOrgId", "push", "refresh"]);
    expect(onCreated).toHaveBeenCalledWith(ORG);
  });

  it("sends one request while the first is pending", async () => {
    let resolve: (v: unknown) => void = () => {};
    post.mockImplementation(() => new Promise((r) => (resolve = r)));
    render(<CreateOrgForm />);
    await userEvent.type(field(), "Studio Two");
    await userEvent.click(submit());
    expect(screen.getByRole("button", { name: "Creating…" })).toBeDisabled();
    await userEvent.type(field(), "{Enter}");
    expect(post).toHaveBeenCalledTimes(1);
    resolve({ data: ORG, response: new Response(null, { status: 201 }) });
  });

  it("shows a 409 and keeps the name", async () => {
    post.mockResolvedValue({
      error: { detail: "An organization with this name already exists" },
      response: new Response(null, { status: 409 }),
    });
    render(<CreateOrgForm />);
    await userEvent.type(field(), "Studio Two");
    await userEvent.click(submit());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "An organization with this name already exists",
    );
    expect(field()).toHaveValue("Studio Two");
    expect(setOrgId).not.toHaveBeenCalled();
  });
});
