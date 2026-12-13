import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ShareActions } from "./ShareActions";

const TOKEN = "tok-123";

function stubClipboard(writeText: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
}

afterEach(() => {
  Reflect.deleteProperty(navigator, "clipboard");
});

describe("ShareActions", () => {
  it("copies the absolute client link and confirms it", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    stubClipboard(writeText);
    render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy client link" }));
    expect(await screen.findByRole("button", { name: "Link copied" })).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/share/${TOKEN}`);
    expect(screen.getByRole("status")).toHaveTextContent("Client link copied");
  });

  it("shows the link in a read-only field when copying fails", async () => {
    stubClipboard(() => Promise.reject(new Error("denied")));
    render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy client link" }));
    const field = await screen.findByRole("textbox", { name: /Copy the link yourself/ });
    expect(field).toHaveValue(`${window.location.origin}/share/${TOKEN}`);
    expect(field).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Link copied" })).not.toBeInTheDocument();
  });

  it("falls back the same way with no clipboard at all", async () => {
    render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy client link" }));
    expect(await screen.findByRole("textbox", { name: /Copy the link yourself/ })).toHaveValue(
      `${window.location.origin}/share/${TOKEN}`,
    );
  });

  it("opens the client view in print mode in a new tab", () => {
    render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    const pdf = screen.getByRole("link", { name: "Export PDF" });
    expect(pdf).toHaveAttribute("href", `/share/${TOKEN}?print=1`);
    expect(pdf).toHaveAttribute("target", "_blank");
  });

  it("opens the contract draft in a new tab (#131)", () => {
    render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    const contract = screen.getByRole("link", { name: "Contract draft" });
    expect(contract).toHaveAttribute("href", "/contract/42");
    expect(contract).toHaveAttribute("target", "_blank");
  });

  it("asks to save first while edits are unsaved", () => {
    const { rerender } = render(<ShareActions offerId={42} token={TOKEN} unsaved={0} />);
    expect(screen.queryByText(/Save first/)).not.toBeInTheDocument();
    rerender(<ShareActions offerId={42} token={TOKEN} unsaved={2} />);
    expect(screen.getByText("Save first: the client sees the last saved offer.")).toBeInTheDocument();
  });
});
