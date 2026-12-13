import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/vault/VaultView", () => ({ VaultView: () => null }));

import VaultRoute from "@/app/(console)/vault/page";

describe("Vault route", () => {
  it("renders the Inventory Vault heading", () => {
    render(<VaultRoute />);
    expect(screen.getByRole("heading", { level: 1, name: "Inventory Vault" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Everything the group can sell beyond creator posts: placements in productions, events and catalog tracks.",
      ),
    ).toBeInTheDocument();
  });
});
