import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const del = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { DELETE: (...args: unknown[]) => del(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { DeleteRowButton } from "./DeleteRowButton";

afterEach(() => vi.clearAllMocks());

describe("DeleteRowButton", () => {
  it("deletes an own brand, then refreshes", async () => {
    del.mockResolvedValue({ response: new Response(null, { status: 204 }) });
    render(<DeleteRowButton path="/api/entities/{entity_id}" id={3} label="Vidra Productions" />);
    await userEvent.click(screen.getByRole("button", { name: "Delete Vidra Productions" }));
    expect(del).toHaveBeenCalledWith("/api/entities/{entity_id}", { params: { path: { entity_id: 3 } } });
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("deletes a sponsor by its id", async () => {
    del.mockResolvedValue({ response: new Response(null, { status: 204 }) });
    render(<DeleteRowButton path="/api/sponsors/{sponsor_id}" id={5} label="Pepsi" />);
    await userEvent.click(screen.getByRole("button", { name: "Delete Pepsi" }));
    expect(del).toHaveBeenCalledWith("/api/sponsors/{sponsor_id}", { params: { path: { sponsor_id: 5 } } });
  });

  it("shows why a brand in use cannot be deleted, and keeps the row", async () => {
    del.mockResolvedValue({
      error: { detail: "Global Records is still used by 4 creators and 0 productions" },
      response: new Response(null, { status: 409 }),
    });
    render(<DeleteRowButton path="/api/entities/{entity_id}" id={1} label="Global Records" />);
    await userEvent.click(screen.getByRole("button", { name: "Delete Global Records" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Global Records is still used by 4 creators and 0 productions",
    );
    expect(refresh).not.toHaveBeenCalled();
  });
});
