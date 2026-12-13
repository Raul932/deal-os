import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import suggestions from "../../../contracts/mocks/catalog_suggestions.json";
import type { CatalogSuggestion } from "@/lib/setup";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { SuggestionRow } from "./SuggestionRow";

const [smile, feetz] = suggestions as CatalogSuggestion[];
const ok = (status: number) => Promise.resolve({ data: {}, response: new Response(null, { status }) });
const fail = (status: number, detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status }) });

beforeEach(() => post.mockImplementation(() => ok(201)));
afterEach(() => vi.clearAllMocks());

function show(s: CatalogSuggestion) {
  render(
    <ul>
      <SuggestionRow suggestion={s} categories={["beauty", "fashion"]} />
    </ul>,
  );
}

const approveBody = () => post.mock.calls[0][1];

describe("SuggestionRow", () => {
  it("approves with the edited brand from the keyboard", async () => {
    show(smile);
    await userEvent.click(screen.getByRole("button", { name: "Approve Smile Provide" }));
    const brand = screen.getByRole("textbox", { name: "Brand" });
    expect(brand).toHaveFocus();
    await userEvent.clear(brand);
    await userEvent.type(brand, "Smile Provide RO{Enter}");
    expect(post).toHaveBeenCalledWith("/api/sponsors/suggestions/{suggestion_id}/approve", {
      params: { path: { suggestion_id: 1 } },
      body: { brand: "Smile Provide RO" },
    });
    expect(refresh).toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Re-checking posts for Smile Provide RO…");
  });

  it("needs a category when the suggestion has none", async () => {
    show(feetz);
    await userEvent.click(screen.getByRole("button", { name: "Approve Feetz & Co" }));
    const add = screen.getByRole("button", { name: "Add to catalog" });
    expect(add).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Category" }), "fashion");
    await userEvent.click(add);
    expect(approveBody()).toEqual({ params: { path: { suggestion_id: 2 } }, body: { category: "fashion" } });
  });

  it("dismisses", async () => {
    post.mockImplementation(() => ok(204));
    show(smile);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Smile Provide" }));
    expect(post).toHaveBeenCalledWith("/api/sponsors/suggestions/{suggestion_id}/dismiss", {
      params: { path: { suggestion_id: 1 } },
    });
    expect(refresh).toHaveBeenCalled();
  });

  it("shows a refusal and keeps the form", async () => {
    post.mockImplementation(() => fail(409, "Smile Provide is already in the catalog"));
    show(smile);
    await userEvent.click(screen.getByRole("button", { name: "Approve Smile Provide" }));
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Smile Provide is already in the catalog");
    expect(screen.getByRole("button", { name: "Add to catalog" })).toBeEnabled();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("cancels with Escape", async () => {
    show(smile);
    await userEvent.click(screen.getByRole("button", { name: "Approve Smile Provide" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
  });
});
