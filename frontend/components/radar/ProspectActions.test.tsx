import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { ProspectActions } from "./ProspectActions";

afterEach(() => vi.clearAllMocks());

const ok = () => ({ data: {}, response: new Response(null, { status: 200 }) });

describe("ProspectActions", () => {
  it("shortlists with the typed note", async () => {
    post.mockResolvedValue(ok());
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Shortlist Ana Pop" }));
    await userEvent.type(screen.getByLabelText("Note (optional)"), "call Monday");
    await userEvent.click(screen.getByRole("button", { name: "Save to shortlist" }));
    expect(post).toHaveBeenCalledWith("/api/radar/future-stars/prospects/{prospect_id}/shortlist", {
      params: { path: { prospect_id: 7 } },
      body: { note: "call Monday" },
    });
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends no note when the field is blank", async () => {
    post.mockResolvedValue(ok());
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Shortlist Ana Pop" }));
    await userEvent.click(screen.getByRole("button", { name: "Save to shortlist" }));
    expect(post.mock.calls[0]![1]).toMatchObject({ body: { note: null } });
  });

  it("dismisses and refreshes", async () => {
    post.mockResolvedValue(ok());
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Ana Pop" }));
    expect(post).toHaveBeenCalledWith("/api/radar/future-stars/prospects/{prospect_id}/dismiss", {
      params: { path: { prospect_id: 7 } },
    });
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends one dismiss request on a double click", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    // Two clicks in one tick, before React re-renders the buttons disabled.
    const button = screen.getByRole("button", { name: "Dismiss Ana Pop" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("sends one shortlist request on a double click of Save", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Shortlist Ana Pop" }));
    const save = screen.getByRole("button", { name: "Save to shortlist" });
    fireEvent.click(save);
    fireEvent.click(save);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("offers no Shortlist button once shortlisted", () => {
    render(<ProspectActions id={7} name="Ana Pop" shortlisted />);
    expect(screen.queryByRole("button", { name: "Shortlist Ana Pop" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dismiss Ana Pop" })).toBeInTheDocument();
  });

  it("shows an error and keeps the card when dismiss fails", async () => {
    post.mockResolvedValue({ error: { detail: "boom" }, response: new Response(null, { status: 500 }) });
    render(<ProspectActions id={7} name="Ana Pop" shortlisted={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss Ana Pop" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });
});
