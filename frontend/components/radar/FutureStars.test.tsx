import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import prospects from "../../../contracts/mocks/star_prospects.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { FutureStars } from "./FutureStars";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = { error: { detail: "boom" }, response: { ok: false, status: 500 } };

type Mock = (typeof prospects)[number];

// The mock with no check on Mihai, for the tests about the shortlist and the filters.
const noReject = prospects.map((p) => (p.name.startsWith("Mihai") ? { ...p, check: null } : p));

const dana = {
  ...prospects[2]!,
  id: 4,
  name: "Dana Ionescu (mock)",
  platform: "instagram",
  handles: { youtube_channel_id: null, youtube_handle: null, tiktok_handle: null, instagram_handle: "dana.ig" },
  followers: 40000,
  growth_pct: 38.4,
  growth_months: 3,
  reasons: [
    { ...prospects[0]!.reasons[0]! },
    { ...prospects[0]!.reasons[2]! },
  ],
  check: {
    ...prospects[0]!.check!,
    verdict: "doubtful",
    followers_seen: 39000,
    posts_30d: 2,
    median_views: 1500,
    views_ratio: 0.0375,
    reasons: ["12 posts seen, 2 in the last 30 days (needs 3)"],
    screenshot_url: "/media/prospect_checks/4.png",
  },
} as unknown as Mock;

async function renderTab(data: unknown = prospects, filter: "all" | "confirmed" | "shortlisted" = "all") {
  get.mockResolvedValue(ok(data));
  render(await FutureStars({ filter }));
}

const card = (name: string) => screen.getByRole("heading", { level: 3, name }).closest("li")!;

describe("FutureStars", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
  });

  it("reads the prospects after io()", async () => {
    await renderTab();
    expect(io).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/radar/future-stars/prospects");
  });

  it("shows each prospect with platform, handle link, followers and found-via links", async () => {
    await renderTab();
    const ana = within(card("Ana Popescu (mock)"));
    expect(ana.getByText("TikTok")).toBeInTheDocument();
    expect(ana.getByRole("link", { name: /@ana\.popescu\.mock/ })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/@ana.popescu.mock",
    );
    expect(ana.getByText("42k followers")).toBeInTheDocument();
    const found = ana.getByRole("link", { name: /#romania/ });
    expect(found).toHaveAttribute("href", prospects[0]!.reasons[1]!.evidence_url);
    expect(found).toHaveAttribute("target", "_blank");
    expect(ana.getByRole("link", { name: /“vlog romania” on TikTok/ })).toBeInTheDocument();
    expect(within(card("Cristi Râde (mock)")).getByText("Followers unknown")).toBeInTheDocument();
  });

  it("labels a language-only Romanian as an estimate and a country match as confirmed", async () => {
    await renderTab();
    expect(within(card("Ana Popescu (mock)")).getByText("Romanian (confirmed by country)")).toBeInTheDocument();
    const estimated = prospects.find((p) => p.romanian_by === "language")!;
    expect(within(card(estimated.name)).getByText("Romanian (estimated from language)")).toBeInTheDocument();
  });

  it("marks the shortlisted with their note and counts the filters", async () => {
    await renderTab(noReject);
    const mihai = within(card("Mihai Joacă (mock)"));
    expect(mihai.getByText("Shortlisted")).toBeInTheDocument();
    expect(mihai.getByText("Gaming, fast growth: contact this week")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All (3)" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Confirmed (1)" })).toHaveAttribute(
      "href",
      "/radar?tab=future-stars&filter=confirmed",
    );
    expect(within(screen.getByRole("navigation", { name: "Filter prospects" })).getAllByRole("link")).toHaveLength(3);
    expect(screen.getByRole("link", { name: "Shortlisted (1)" })).toHaveAttribute(
      "href",
      "/radar?tab=future-stars&filter=shortlisted",
    );
  });

  it("filters to the shortlisted", async () => {
    await renderTab(noReject, "shortlisted");
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Mihai Joacă (mock)",
    ]);
    expect(screen.getByRole("link", { name: "Shortlisted (1)" })).toHaveAttribute("aria-current", "page");
  });

  it("filters to the confirmed", async () => {
    await renderTab(noReject, "confirmed");
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Ana Popescu (mock)",
    ]);
    expect(screen.getByRole("link", { name: "Confirmed (1)" })).toHaveAttribute("aria-current", "page");
  });

  it("names the Influencers.club database in the intro", async () => {
    await renderTab();
    expect(screen.getByText(/the Influencers\.club database/)).toBeInTheDocument();
  });

  it("shows the profile check progress", async () => {
    await renderTab();
    expect(screen.getByText("Profile check: 2 of 3 checked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Prepare next 10" })).toBeInTheDocument();
  });

  it("moves a rejected prospect out of the list and the counts into a closed Rejected group", async () => {
    await renderTab();
    const list = screen.getByRole("list", { name: "Prospects" });
    expect(within(list).queryByText("Mihai Joacă (mock)")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All (2)" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Shortlisted (0)" })).toBeInTheDocument();
    const group = screen.getByText("Rejected by the profile check (1)").closest("details")!;
    expect(group).not.toHaveAttribute("open");
    expect(within(group).getByText("Mihai Joacă (mock)")).toBeInTheDocument();
    expect(within(group).getByText("Rejected")).toBeInTheDocument();
    expect(within(group).getByText("The account is a brand, not a person")).toBeInTheDocument();
  });

  it("shows the verdict as a word, the sources, the growth and the check with its screenshot", async () => {
    await renderTab([...prospects, dana]);
    const d = within(card("Dana Ionescu (mock)"));
    expect(d.getByText("Doubtful")).toBeInTheDocument();
    expect(d.getByText("Found by 2 sources")).toBeInTheDocument();
    expect(d.getByText("+38% followers in 3 months · Influencers.club")).toBeInTheDocument();
    expect(d.getByText("12 posts seen, 2 in the last 30 days (needs 3)")).toBeInTheDocument();
    expect(d.getByText("3.8% of followers")).toBeInTheDocument();
    expect(d.getByText("Content")).toBeInTheDocument();
    expect(d.getByText("Speaks to camera (seen)")).toBeInTheDocument();
    expect(d.getByText(prospects[0]!.check!.content_style_reason!)).toBeInTheDocument();
    expect(d.getByText("Ad-friendly")).toBeInTheDocument();
    expect(d.getByText("From frames and captions, not audio")).toBeInTheDocument();
    expect(d.getByText("Yes")).toBeInTheDocument();
    expect(d.getByText(prospects[0]!.check!.ad_risks_reason!)).toBeInTheDocument();
    const shot = d.getByRole("link", { name: /Screenshot/ });
    expect(shot).toHaveAttribute("href", expect.stringMatching(/\/media\/prospect_checks\/4\.png$/));
    expect(shot).toHaveAttribute("target", "_blank");
    expect(within(card("Ana Popescu (mock)")).getByText("Confirmed")).toBeInTheDocument();
    expect(within(card("Ana Popescu (mock)")).getByText("Found by 3 sources")).toBeInTheDocument();
    expect(within(card("Cristi Râde (mock)")).getByText("Not checked yet")).toBeInTheDocument();
  });

  it("links an Instagram prospect to instagram.com", async () => {
    await renderTab([...prospects, dana]);
    const d = within(card("Dana Ionescu (mock)"));
    expect(d.getByText("Instagram")).toBeInTheDocument();
    expect(d.getByRole("link", { name: /@dana\.ig/ })).toHaveAttribute("href", "https://www.instagram.com/dana.ig/");
  });

  it("says ranking and brand safety are coming next, and shows no score", async () => {
    await renderTab();
    expect(screen.getByText(/Ranking and brand-safety check: coming next/)).toBeInTheDocument();
    expect(screen.queryByText(/Score/)).not.toBeInTheDocument();
  });

  it("has Discover in the tab", async () => {
    await renderTab();
    expect(screen.getByRole("button", { name: "Discover" })).toBeInTheDocument();
  });

  it("shows the empty state with no prospects", async () => {
    await renderTab([]);
    expect(screen.getByText("No prospects yet.")).toBeInTheDocument();
  });

  it("shows the load error, never stand-in data", async () => {
    get.mockResolvedValue(fail);
    render(await FutureStars({ filter: "all" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 3 })).not.toBeInTheDocument();
  });
});
