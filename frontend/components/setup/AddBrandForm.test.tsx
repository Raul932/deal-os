import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { AddBrandForm } from "./AddBrandForm";

afterEach(() => vi.clearAllMocks());

const name = () => screen.getByRole("textbox", { name: "Brand name" });
const add = () => screen.getByRole("button", { name: /Add brand|Adding/ });
const created = () =>
  Promise.resolve({
    data: { id: 3, name: "Vidra Productions", kind: "production_company" },
    response: new Response(null, { status: 201 }),
  });

describe("AddBrandForm", () => {
  it("keeps Add disabled for an empty or blank name", async () => {
    render(<AddBrandForm />);
    expect(add()).toBeDisabled();
    await userEvent.type(name(), "  ");
    expect(add()).toBeDisabled();
  });

  it("adds a brand with its kind, clears the name and refreshes the list", async () => {
    post.mockImplementation(created);
    render(<AddBrandForm />);
    await userEvent.type(name(), "Vidra Productions");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "Production company");
    await userEvent.click(add());
    expect(post).toHaveBeenCalledWith("/api/entities", {
      body: { name: "Vidra Productions", kind: "production_company" },
    });
    expect(name()).toHaveValue("");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("defaults the kind to Label", async () => {
    post.mockImplementation(created);
    render(<AddBrandForm />);
    await userEvent.type(name(), "Global Records{Enter}");
    expect(post).toHaveBeenCalledWith("/api/entities", { body: { name: "Global Records", kind: "label" } });
  });

  it("sends one request while the first is pending", async () => {
    post.mockImplementation(() => new Promise(() => {}));
    render(<AddBrandForm />);
    await userEvent.type(name(), "Vidra Productions");
    await userEvent.click(add());
    expect(add()).toBeDisabled();
    await userEvent.type(name(), "{Enter}");
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("shows a 409 and keeps the name", async () => {
    post.mockResolvedValue({
      error: { detail: "Vidra Productions already exists" },
      response: new Response(null, { status: 409 }),
    });
    render(<AddBrandForm />);
    await userEvent.type(name(), "Vidra Productions");
    await userEvent.click(add());
    expect(await screen.findByRole("alert")).toHaveTextContent("Vidra Productions already exists");
    expect(name()).toHaveValue("Vidra Productions");
    expect(refresh).not.toHaveBeenCalled();
  });
});
