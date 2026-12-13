import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/vault/VaultView", () => ({ VaultView: () => null }));

import VaultRoute from "@/app/(console)/vault/page";

describe("Vault route", () => {
  it("opens with the workspace label, the headline and the sentence", () => {
    render(<VaultRoute />);
    expect(screen.getByText("Inventory Vault")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Everything the group can sell beyond creator posts.",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Placements in productions, events and catalog tracks."),
    ).toBeInTheDocument();
  });
});
