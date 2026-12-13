import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { CreatorSummary } from "@/lib/creators";
import creatorsFixture from "../../contracts/mocks/creators.json";
import { CreatorCard } from "./CreatorCard";

const creators = creatorsFixture as CreatorSummary[];

const anda: CreatorSummary = {
  id: 1,
  name: "Anda Ionescu",
  entity_id: 1,
  entity_name: "Global Records",
  is_roster: true,
  handles: { youtube_handle: "@anda", tiktok_handle: "@anda" },
  avatar_url: null,
  median_views_10: 950000,
  comments_to_views: 0.021,
  index_status: "ready",
  paid_exposures_count: 1,
  active_cooldowns_count: 1,
  is_premium: false,
  refused_categories: [],
  category_factors: {},
  platforms: [],
};

describe("CreatorCard", () => {
  it("falls back to initials when the avatar already failed before hydration", () => {
    const spy = vi.spyOn(HTMLImageElement.prototype, "complete", "get").mockReturnValue(true);
    try {
      const { container } = render(
        <CreatorCard creator={{ ...anda, avatar_url: "https://example.test/dead.jpg" }} />,
      );
      expect(container.querySelector("img")).toBeNull();
      expect(screen.getByText("AI")).toBeInTheDocument();
    } finally {
      spy.mockRestore();
    }
  });

  it("links to the creator's profile", () => {
    render(<CreatorCard creator={anda} index={0} />);
    const link = screen.getByRole("link", { name: /Anda Ionescu/ });
    expect(link).toHaveAttribute("href", "/creators/1");
  });

  it("staggers its rise by its place in the grid", () => {
    render(<CreatorCard creator={anda} index={3} />);
    expect(screen.getByRole("link", { name: /Anda Ionescu/ })).toHaveStyle({ animationDelay: "120ms" });
  });

  it("shows median views and engagement with their captions", () => {
    render(<CreatorCard creator={anda} />);
    expect(screen.getByText("950K")).toBeInTheDocument();
    expect(screen.getByText("median views · last 10")).toBeInTheDocument();
    expect(screen.getByText("2.1%")).toBeInTheDocument();
    expect(screen.getByText("comments per view")).toBeInTheDocument();
  });

  it("shows the cooldown as an amber pill and the paid posts as a muted one", () => {
    render(<CreatorCard creator={anda} />);
    expect(screen.getByText("1 active cooldown")).toHaveClass("text-warn");
    expect(screen.getByText("1 paid post")).toHaveClass("text-muted-foreground");
  });

  it("says No paid posts for a clean ledger, in a muted pill", () => {
    render(<CreatorCard creator={{ ...anda, paid_exposures_count: 0, active_cooldowns_count: 0 }} />);
    expect(screen.getByText("No paid posts")).toHaveClass("text-muted-foreground");
  });

  it("names the agency and the list under the name", () => {
    const { rerender } = render(<CreatorCard creator={anda} />);
    expect(screen.getByText("Global Records · Roster")).toBeInTheDocument();
    rerender(<CreatorCard creator={{ ...anda, is_roster: false }} />);
    expect(screen.getByText("Global Records · Market creator")).toBeInTheDocument();
    rerender(<CreatorCard creator={{ ...anda, entity_name: null, is_roster: false }} />);
    expect(screen.getByText("Market creator")).toBeInTheDocument();
  });

  it("shows a dash for metrics a creator does not have yet", () => {
    render(<CreatorCard creator={{ ...anda, median_views_10: null, comments_to_views: null }} />);
    expect(screen.getAllByText("—")).toHaveLength(2);
  });

  it("shows initials without an avatar", () => {
    render(<CreatorCard creator={anda} />);
    expect(screen.getByText("AI")).toBeInTheDocument();
  });

  it("falls back to initials when the avatar fails to load", () => {
    const { container } = render(
      <CreatorCard creator={{ ...anda, avatar_url: "https://example.test/a.jpg" }} />,
    );
    const img = container.querySelector("img");
    expect(img).toHaveAttribute("alt", "");
    expect(screen.queryByText("AI")).toBeNull();
    fireEvent.error(img!);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("AI")).toBeInTheDocument();
  });

  it("shows a verified audience's badge and chips", () => {
    const vlad = creators.find((c) => c.audience_source === "verified")!;
    render(<CreatorCard creator={vlad} />);
    expect(screen.getByText("Verified audience")).toBeInTheDocument();
    expect(screen.getByText("18–24 46%")).toBeInTheDocument();
  });

  it("shows an estimate with its confidence", () => {
    render(<CreatorCard creator={creators[0]!} />);
    expect(screen.getByText("Estimated · High confidence")).toBeInTheDocument();
  });

  it("shows no audience without one", () => {
    render(<CreatorCard creator={{ ...anda, audience: null }} />);
    expect(screen.queryByText(/Estimated|Verified/)).toBeNull();
  });
});
