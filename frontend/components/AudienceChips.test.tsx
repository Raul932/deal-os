import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import profile from "../../contracts/mocks/creator_profile.json";
import type { Audience } from "@/lib/audience";
import { AudienceChips } from "./AudienceChips";

const estimate = profile.estimated_audience as Audience;
const verified = profile.verified_audience as Audience;

describe("AudienceChips", () => {
  it("shows a verified audience's badge without a confidence", () => {
    render(<AudienceChips audience={verified} />);
    expect(screen.getByText("Verified audience")).toBeInTheDocument();
    expect(screen.queryByText(/confidence/)).toBeNull();
  });

  it("shows an estimate's confidence and its chips", () => {
    render(<AudienceChips audience={estimate} />);
    expect(screen.getByText("Estimated · High confidence")).toBeInTheDocument();
    expect(screen.getByText("18–24 · 48%")).toBeInTheDocument();
    expect(screen.getByText("RO 82%")).toBeInTheDocument();
  });

  it("renders nothing without an audience", () => {
    const { container } = render(<AudienceChips audience={null} />);
    expect(container.firstChild).toBeNull();
  });
});
