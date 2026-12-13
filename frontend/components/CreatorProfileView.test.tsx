import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CreatorProfile } from "@/lib/creators";
import type { Exposure } from "@/lib/exposure";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
const refresh = vi.fn();
const back = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh, back }),
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

import { CreatorProfileView } from "./CreatorProfileView";
import { CreatorSheet } from "./creators/CreatorSheet";

function exposure(over: Partial<Exposure> & Pick<Exposure, "id" | "posted_at">): Exposure {
  return {
    creator_id: 12,
    creator_name: "Anda Ionescu",
    brand: "Coca-Cola",
    category: "soft_drinks",
    exposure_type: "paid_ad",
    platform: "tiktok",
    post_url: `https://www.tiktok.com/@anda/video/${over.id}`,
    evidence_url: `https://www.tiktok.com/@anda/video/${over.id}`,
    evidence_frame_url: "https://example.test/cover.jpg",
    ...over,
  };
}

const profile: CreatorProfile = {
  creator: {
    id: 12,
    name: "Anda Ionescu",
    entity_name: "Global Records",
    is_roster: true,
    handles: { youtube_handle: "@anda", tiktok_handle: "@anda.tt" },
    median_views_10: 950000,
    comments_to_views: 0.021,
    index_status: "ready",
    paid_exposures_count: 2,
    active_cooldowns_count: 1,
    is_premium: false,
    refused_categories: [],
    category_factors: {},
    platforms: [],
  },
  metrics: {
    median_views_10: 950000,
    comments_to_views: 0.021,
    posts_per_week: 3.5,
    content_items_count: 48,
  },
  exposures: [
    exposure({ id: 7, posted_at: "2026-11-02T18:00:00Z" }),
    exposure({ id: 3, posted_at: "2026-08-01T18:00:00Z" }),
    exposure({
      id: 9,
      posted_at: "2026-11-20T18:00:00Z",
      brand: "Glovo",
      exposure_type: "organic_visual",
    }),
  ],
  watch_reasons: [],
  cooldowns: [
    {
      creator_id: 12,
      creator_name: "Anda Ionescu",
      brand: "Coca-Cola",
      category: "soft_drinks",
      started_at: "2026-11-02",
      ends_at: "2027-01-01",
      days_left: 23,
      exposure_id: 7,
    },
  ],
  pricing: {
    mode: "cpm",
    base_eur: 13300,
    cpm_eur: 14,
    tier_cpm_eur: 14,
    other_factor: 1,
    partner_factor: 0.9,
    listed: [
      { category: "beer", default_factor: 1.4, own_factor: null, refused: false, price_eur: 18620 },
    ],
    categories: ["beer", "betting"],
  },
};

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const view = (id: string) => CreatorProfileView({ params: Promise.resolve({ id }) });
const ENTITIES = [{ id: 1, name: "Global Records", kind: "label" }];

/** The profile for the creator path, the agencies for `/api/entities`. */
function serve(p: CreatorProfile) {
  get.mockImplementation(async (path: string) => ok(path === "/api/entities" ? ENTITIES : p));
}

describe("CreatorProfileView", () => {
  beforeEach(() => {
    get.mockReset();
    serve(profile);
  });

  it("puts Edit details in the header, with the agencies loaded", async () => {
    render(await view("12"));
    expect(get).toHaveBeenCalledWith("/api/entities");
    const header = screen.getByRole("heading", { level: 1 }).closest("header") as HTMLElement;
    expect(within(header).getByRole("button", { name: "Edit details" })).toBeInTheDocument();
  });

  it("gives the name the id the drawer is labelled by", async () => {
    render(await view("12"));
    expect(screen.getByRole("heading", { level: 1, name: "Anda Ionescu" })).toHaveAttribute(
      "id",
      "creator-name",
    );
  });

  it("joins the handles on one line under the agency", async () => {
    render(await view("12"));
    expect(screen.getByRole("link", { name: "YouTube @anda" })).toHaveAttribute(
      "href",
      "https://www.youtube.com/@anda",
    );
    expect(screen.getByRole("link", { name: "TikTok @anda.tt" })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/@anda.tt",
    );
  });

  it("still shows the profile when the agencies fail to load", async () => {
    get.mockImplementation(async (path: string) =>
      path === "/api/entities" ? Promise.reject(new TypeError("fetch failed")) : ok(profile),
    );
    render(await view("12"));
    expect(screen.getByRole("heading", { level: 1, name: "Anda Ionescu" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit details" })).toBeInTheDocument();
  });

  it("fetches the creator by id", async () => {
    render(await view("12"));
    expect(get).toHaveBeenCalledWith("/api/creators/{creator_id}", {
      params: { path: { creator_id: 12 } },
    });
  });

  it("shows the header and the metrics", async () => {
    render(await view("12"));
    expect(screen.getByRole("heading", { level: 1, name: "Anda Ionescu" })).toBeInTheDocument();
    expect(screen.getByText("Global Records · Roster")).toBeInTheDocument();
    const metrics = within(screen.getByRole("region", { name: "Metrics" }));
    expect(metrics.getByText("Median views")).toBeInTheDocument();
    expect(metrics.getByText("Comments / view")).toBeInTheDocument();
    expect(metrics.getByText("Posts / week")).toBeInTheDocument();
    expect(metrics.getByText("Items indexed")).toBeInTheDocument();
    expect(metrics.getByText("950K")).toBeInTheDocument();
    expect(metrics.getByText("2.1%")).toBeInTheDocument();
    expect(metrics.getByText("3.5")).toBeInTheDocument();
    expect(metrics.getByText("48")).toBeInTheDocument();
  });

  it("shows the content profile when the creator has one", async () => {
    const text = "She films comedy sketches about student life for young adults, in an ironic tone.";
    const { unmount } = render(await view("12"));
    expect(screen.queryByRole("region", { name: "Content profile" })).not.toBeInTheDocument();
    unmount();
    serve({ ...profile, creator: { ...profile.creator, content_profile: text } });
    render(await view("12"));
    const region = within(screen.getByRole("region", { name: "Content profile" }));
    expect(region.getByText(text)).toBeInTheDocument();
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings.indexOf("Content profile")).toBe(headings.indexOf("Metrics") + 1);
  });

  it("shows the Pricing section before the metrics", async () => {
    render(await view("12"));
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings.indexOf("Pricing")).toBeGreaterThanOrEqual(0);
    expect(headings.indexOf("Pricing")).toBeLessThan(headings.indexOf("Metrics"));
    const pricing = within(screen.getByRole("region", { name: "Pricing" }));
    expect(pricing.getByRole("rowheader", { name: "Beer" })).toBeInTheDocument();
    expect(pricing.getByText("€18,620.00")).toBeInTheDocument();
  });

  it("lists active cooldowns, and hides the section when there are none", async () => {
    const { unmount } = render(await view("12"));
    const cooldowns = within(screen.getByRole("region", { name: "Active cooldowns" }));
    const line = cooldowns.getByRole("listitem");
    expect(line).toHaveTextContent("Coca-Cola · Soft drinks · ends 1 Jan 2027 · 23 days left");
    expect(line).toHaveClass("text-warn");
    unmount();
    get.mockResolvedValueOnce(ok({ ...profile, cooldowns: [] }));
    render(await view("12"));
    expect(screen.queryByRole("region", { name: "Active cooldowns" })).toBeNull();
  });

  it("shows the exposure timeline newest first with ledger badges", async () => {
    render(await view("12"));
    const items = within(screen.getByRole("list", { name: "Exposure timeline" })).getAllByRole(
      "listitem",
    );
    expect(items.map((li) => li.querySelector("time")?.getAttribute("datetime"))).toEqual([
      "2026-11-20T18:00:00Z",
      "2026-11-02T18:00:00Z",
      "2026-08-01T18:00:00Z",
    ]);
    expect(within(items[0]).getByRole("button")).toHaveTextContent("Organic visual");
    expect(within(items[1]).getByRole("button")).toHaveTextContent(
      "Paid ad · cooldown, 23 days left",
    );
    expect(within(items[2]).getByRole("button")).toHaveTextContent("Paid ad · cooldown over");
  });

  it("opens the evidence of the paid post on its badge", async () => {
    render(await view("12"));
    await userEvent.click(screen.getByRole("button", { name: /cooldown, 23 days left/ }));
    await screen.findByRole("dialog");
    expect(screen.getByRole("link", { name: /Open original post/ })).toHaveAttribute(
      "href",
      "https://www.tiktok.com/@anda/video/7",
    );
  });

  it("draws each exposure with its dot in the tone of its pill", async () => {
    render(await view("12"));
    const items = within(screen.getByRole("list", { name: "Exposure timeline" })).getAllByRole(
      "listitem",
    );
    const dot = (li: HTMLElement) => li.querySelector("span[aria-hidden]");
    expect(dot(items[0]!)).toHaveClass("bg-warn");
    expect(dot(items[1]!)).toHaveClass("bg-block");
    expect(dot(items[2]!)).toHaveClass("bg-muted-foreground");
  });

  it("opens the evidence above the drawer, and Escape closes only the evidence", async () => {
    back.mockReset();
    render(<CreatorSheet>{await view("12")}</CreatorSheet>);
    await screen.findByRole("dialog", { name: "Anda Ionescu" });
    await userEvent.click(screen.getByRole("button", { name: /cooldown, 23 days left/ }));
    expect(await screen.findByRole("dialog", { name: "Coca-Cola · Paid ad" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Coca-Cola · Paid ad" })).toBeNull(),
    );
    expect(back).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { level: 1, name: "Anda Ionescu" })).toBeInTheDocument();
  });

  it("goes to not-found for an invalid id without calling the backend", async () => {
    await expect(view("abc")).rejects.toThrow("NEXT_NOT_FOUND");
    await expect(view("0")).rejects.toThrow("NEXT_NOT_FOUND");
    expect(get).not.toHaveBeenCalled();
  });

  it("goes to not-found when the backend does not know the creator", async () => {
    get.mockResolvedValueOnce({
      error: { detail: "Creator not found" },
      response: { ok: false, status: 404 },
    });
    await expect(view("99")).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("shows org copy, not not-found, when the org cookie is stale", async () => {
    get.mockResolvedValueOnce({
      error: { detail: "Unknown organization: 24" },
      response: { ok: false, status: 404 },
    });
    render(await view("12"));
    expect(screen.getByRole("alert")).toHaveTextContent("This organization no longer exists");
  });

  it("shows an error, and no metrics, when the backend is unreachable", async () => {
    get.mockRejectedValueOnce(new TypeError("fetch failed"));
    render(await view("12"));
    expect(screen.getByRole("alert")).toHaveTextContent("Can't reach the backend");
    expect(screen.queryByRole("region", { name: "Metrics" })).toBeNull();
  });

  it("says so when the ledger is empty", async () => {
    get.mockResolvedValueOnce(ok({ ...profile, exposures: [], cooldowns: [] }));
    render(await view("12"));
    expect(screen.getByText("No brand exposures in the ledger.")).toBeInTheDocument();
  });

  it("shows the verified audience when there is one, else the estimate", async () => {
    const estimate = {
      source: "estimated" as const,
      age_band_shares: { "18-24": 0.6, "25-34": 0.4 },
      country_shares: { RO: 1 },
      language_mix: { ro: 1 },
      confidence: 0.5,
    };
    serve({ ...profile, estimated_audience: estimate });
    const { unmount } = render(await view("12"));
    const section = within(screen.getByRole("region", { name: "Audience" }));
    expect(section.getByText("Estimated · Medium confidence")).toBeInTheDocument();
    unmount();

    const verified = { ...estimate, source: "verified" as const, verified_via: "oauth" as const, confidence: null };
    serve({ ...profile, estimated_audience: estimate, verified_audience: verified });
    render(await view("12"));
    expect(screen.getByRole("region", { name: "Audience" })).toHaveTextContent("Verified audience");
  });
});
