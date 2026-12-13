import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/CreatorList", () => ({ CreatorList: () => null }));

import CreatorsRoute from "@/app/(console)/creators/page";

describe("Creators route", () => {
  it("opens with the workspace label, the headline and the sentence", () => {
    render(<CreatorsRoute params={Promise.resolve({})} searchParams={Promise.resolve({})} />);
    expect(screen.getByText("Creators")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "The roster and market creators." }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("With metrics and what is in each creator's brand ledger."),
    ).toBeInTheDocument();
  });
});
