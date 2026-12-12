import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Exposure } from "@/lib/exposure";
import { LedgerBadge } from "./LedgerBadge";

const paid: Exposure = {
  id: 7,
  creator_id: 1,
  creator_name: "Anda",
  brand: "Coca-Cola",
  category: "soft_drinks",
  exposure_type: "paid_ad",
  platform: "tiktok",
  post_url: "https://www.tiktok.com/@anda/video/7",
  posted_at: "2026-11-02T18:00:00Z",
  evidence_url: "https://www.tiktok.com/@anda/video/7",
  evidence_frame_url: "https://example.test/cover.jpg",
  matched_text: "#ad @cocacola",
};

const spec = { tone: "hard", label: "Paid ad · cooldown, 23 days left" } as const;

describe("LedgerBadge", () => {
  it("renders the label with its tone as a 44px button", () => {
    render(<LedgerBadge exposure={paid} spec={spec} />);
    const button = screen.getByRole("button", { name: /Paid ad · cooldown, 23 days left/ });
    expect(button).toHaveAttribute("data-tone", "hard");
    expect(button).toHaveClass("min-h-11");
  });

  it("opens the evidence for its exposure on click", async () => {
    render(<LedgerBadge exposure={paid} spec={spec} />);
    await userEvent.click(screen.getByRole("button", { name: /Paid ad/ }));
    const dialog = await screen.findByRole("dialog");
    expect(screen.getByRole("heading", { name: "Coca-Cola" })).toBeInTheDocument();
    expect(dialog).toHaveAccessibleDescription(spec.label);
    expect(screen.getByRole("link", { name: /Open original post/ })).toHaveAttribute(
      "href",
      paid.post_url,
    );
  });
});
