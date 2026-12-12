import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import profile from "../../contracts/mocks/creator_profile.json";
import type { Audience } from "@/lib/audience";
import { AudienceSection } from "./AudienceSection";

const estimate = profile.estimated_audience as Audience;
const verified = profile.verified_audience as Audience;

describe("AudienceSection", () => {
  it("shows an estimate with its confidence, every age band and the sentiment", () => {
    render(<AudienceSection audience={estimate} />);
    const region = screen.getByRole("region", { name: "Audience" });
    expect(region).toHaveTextContent("Estimated · High confidence");
    const ages = within(screen.getByRole("list", { name: "Age bands" })).getAllByRole("listitem");
    expect(ages.map((li) => li.textContent)).toEqual(["13–1712%", "18–2448%", "25–3428%", "35+12%"]);
    const countries = within(screen.getByRole("list", { name: "Countries" })).getAllByRole("listitem");
    expect(countries[0]).toHaveTextContent("RO82%");
    expect(countries[1]).toHaveTextContent("MD7%");
    expect(screen.getByRole("list", { name: "Languages" })).toHaveTextContent("ro93%");
    expect(region).toHaveTextContent("Positive · 0.64");
  });

  it("shows a missing age band as unknown, never 0%", () => {
    for (const audience of [estimate, verified]) {
      const { unmount } = render(<AudienceSection audience={{ ...audience, age_band_shares: { "18-24": 1 } }} />);
      const ages = within(screen.getByRole("list", { name: "Age bands" })).getAllByRole("listitem");
      expect(ages[0]).toHaveTextContent("13–17—");
      expect(ages[0]).not.toHaveTextContent("0%");
      expect(ages[1]).toHaveTextContent("18–24100%");
      unmount();
    }
  });

  it("says the age is unknown when no band is reported", () => {
    render(<AudienceSection audience={{ ...verified, age_band_shares: {} }} />);
    expect(screen.getByText("Age: unknown")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Age bands" })).not.toHaveTextContent("0%");
  });

  it("shows a dash for empty languages and no sentiment row without one", () => {
    render(<AudienceSection audience={verified} />);
    const region = screen.getByRole("region", { name: "Audience" });
    expect(region).toHaveTextContent("Verified audience");
    expect(screen.getByRole("list", { name: "Languages" })).toHaveTextContent("—");
    expect(region).not.toHaveTextContent("Sentiment");
  });

  it("lists the top five countries, then the rest folded into Other", () => {
    const spread = { RO: 0.14, RU: 0.14, MX: 0.06, TR: 0.05, IR: 0.05, FR: 0.05, IN: 0.04, OTHER: 0.47 };
    render(<AudienceSection audience={{ ...estimate, country_shares: spread }} />);
    const rows = within(screen.getByRole("list", { name: "Countries" })).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual(["RO14%", "RU14%", "MX6%", "FR5%", "IR5%", "Other56%"]);
  });

  it("says when there is no audience data", () => {
    render(<AudienceSection audience={null} />);
    expect(screen.getByRole("region", { name: "Audience" })).toHaveTextContent("No audience data yet");
  });
});
