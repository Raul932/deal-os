import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/radar/RadarTabs", () => ({ RadarTabs: () => null }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import Page from "@/app/(console)/radar/page";

describe("Market Radar page", () => {
  it("shows the live radar with no mock-data label", () => {
    render(<Page searchParams={Promise.resolve({})} />);
    expect(screen.getByText("Market Radar")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Spot campaigns running on outside creators and pitch their competitors.",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Mock data")).not.toBeInTheDocument();
  });

  it("has Scan now in the header", () => {
    render(<Page searchParams={Promise.resolve({})} />);
    expect(screen.getByRole("banner")).toContainElement(screen.getByRole("button", { name: "Scan now" }));
  });
});
