import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { sheetDateTime, type ClientAnswer } from "@/lib/share";
import { ClientAnswerBanner, WON_LOCK, WonLockNote } from "./ClientAnswerBanner";

const accepted: ClientAnswer = {
  kind: "accepted",
  name: "Maria Enache",
  note: "Please start in January.",
  tier: "tier1",
  total_eur: 9457.5,
  declined_slot_ids: [],
  at: "2026-12-12T13:20:00Z",
};

describe("ClientAnswerBanner", () => {
  it("shows an accept with the time, the tier, the total and the lock", () => {
    render(<ClientAnswerBanner answer={accepted} />);
    const banner = screen.getByRole("region", { name: "Client answer" });
    expect(banner).toHaveTextContent(
      `Accepted by Maria Enache · ${sheetDateTime(accepted.at)} · Creators only · €9,457.50`,
    );
    expect(banner).toHaveTextContent("“Please start in January.”");
    expect(banner).toHaveTextContent(
      "This deal is locked while it is Won. Set the status back to Sent or Draft to change it.",
    );
  });

  it("names the Tier 2 extras when the client took them", () => {
    render(<ClientAnswerBanner answer={{ ...accepted, tier: "tier2", total_eur: 38457.5 }} />);
    expect(screen.getByRole("region", { name: "Client answer" })).toHaveTextContent(
      "Creators and Tier 2 extras · €38,457.50",
    );
  });

  it("shows a change request with its note and that the link waits for a new version", () => {
    const changes: ClientAnswer = { ...accepted, kind: "changes", tier: null, total_eur: null, note: "Swap the Short." };
    render(<ClientAnswerBanner answer={changes} />);
    const banner = screen.getByRole("region", { name: "Client answer" });
    expect(banner).toHaveTextContent("The client asked for changes");
    expect(banner).toHaveTextContent("“Swap the Short.”");
    expect(banner).toHaveTextContent("The client link shows this note and no buttons until you save a new version.");
    expect(banner).not.toHaveTextContent(WON_LOCK);
  });

  it("a Won deal set by the rep shows only the lock sentence", () => {
    render(<WonLockNote />);
    expect(screen.getByText(WON_LOCK)).toBeInTheDocument();
  });
});
