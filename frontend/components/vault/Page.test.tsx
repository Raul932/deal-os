import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/vault/VaultList", () => ({ VaultList: () => null }));

import VaultRoute from "@/app/(console)/vault/page";

describe("Vault route", () => {
  it("renders the Inventory Vault heading", () => {
    render(<VaultRoute />);
    expect(screen.getByRole("heading", { level: 1, name: "Inventory Vault" })).toBeInTheDocument();
    expect(screen.getByText("Every sellable slot across the group's productions.")).toBeInTheDocument();
  });
});
