import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import rawLeads from "../../../contracts/mocks/radar_leads.json";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import type { RadarLead } from "@/lib/radar";
import { LeadCard } from "./LeadCard";

const [deco, fashion] = rawLeads as RadarLead[];

describe("LeadCard", () => {
  it("shows a creator's stories of one day as one series row (#161)", () => {
    render(<LeadCard lead={deco!} />);
    const rows = within(screen.getByRole("list", { name: "Suspected ads" })).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    const row = within(rows[0]!);
    expect(row.getByText("Story series · 4 stories")).toBeInTheDocument();
    expect(row.getByText("23:02–23:31")).toBeInTheDocument();
    expect(row.getAllByRole("link", { name: /Open/ }).map((a) => a.textContent)).toEqual(["Open first story"]);
  });

  it("keeps a post as a plain row", () => {
    render(<LeadCard lead={fashion!} />);
    const row = within(screen.getByRole("listitem"));
    expect(row.getByRole("link", { name: /Open post/ })).toBeInTheDocument();
    expect(row.queryByText(/Story series/)).toBeNull();
  });

  it("offers Confirm and Dismiss for the lead", () => {
    render(<LeadCard lead={deco!} />);
    expect(screen.getByRole("button", { name: `Confirm ${deco!.brand} as paid` })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Dismiss ${deco!.brand}` })).toBeInTheDocument();
  });
});
