import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/radar/RadarFeed", () => ({ RadarFeed: () => null }));

import Page from "@/app/(console)/radar/page";

describe("Market Radar page", () => {
  it("shows the live radar with no mock-data label", () => {
    render(<Page />);
    expect(screen.getByRole("heading", { name: "Market Radar" })).toBeInTheDocument();
    expect(screen.queryByText("Mock data")).not.toBeInTheDocument();
  });
});
