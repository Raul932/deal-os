import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import campaigns from "../../../contracts/mocks/campaigns.json";
import opportunities from "../../../contracts/mocks/opportunities.json";
import leads from "../../../contracts/mocks/radar_leads.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
const io = vi.fn(async () => {});
vi.mock("next/cache", () => ({ io: () => io() }));
const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, push: vi.fn() }) }));
// A fixed "now" for the Contacted line: the mock's outreach is from 2026-12-11 09:30 UTC.
vi.mock("@/lib/use-now", () => ({ useNow: () => new Date("2026-12-13T12:00:00Z") }));

import { SPEND_FORMULA } from "@/lib/radar";
import { RadarFeed } from "./RadarFeed";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = { error: { detail: "boom" }, response: { ok: false, status: 500 } };

function answer(byPath: Record<string, unknown>) {
  get.mockImplementation(async (path: string) => byPath[path]);
}

async function renderFeed(c: unknown = campaigns, o: unknown = opportunities, l: unknown = []) {
  answer({
    "/api/radar/campaigns": ok(c),
    "/api/radar/opportunities": ok(o),
    "/api/radar/leads": ok(l),
  });
  render(await RadarFeed());
}

const card = (brand: string) =>
  screen.getByRole("heading", { level: 2, name: brand }).closest("article")!;

describe("RadarFeed", () => {
  beforeEach(() => {
    get.mockReset();
    io.mockReset();
    // The "Earlier" cut is 30 days before today: pin today next to the mocks' dates (#166).
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-13T10:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("keeps the backend's campaign order (#166)", async () => {
    await renderFeed([...campaigns].reverse());
    const brands = screen
      .getAllByRole("article")
      .map((a) => within(a).getByRole("heading", { level: 2 }).textContent);
    expect(brands).toEqual([...campaigns].reverse().map((c) => c.brand));
  });

  it("collapses campaigns older than 30 days under Earlier (#166)", async () => {
    const [wolt, vodafone] = campaigns;
    await renderFeed([wolt!, { ...vodafone!, last_seen: "2026-10-19" }]);
    const earlier = screen.getByText("Earlier (1)").closest("details")!;
    expect(earlier).not.toHaveAttribute("open");
    expect(within(earlier).getByText("Last post more than 30 days ago.")).toBeInTheDocument();
    expect(earlier).toContainElement(card("Vodafone"));
    expect(earlier).not.toContainElement(card("Wolt"));
    await userEvent.click(screen.getByText("Earlier (1)"));
    expect(earlier).toHaveAttribute("open");
  });

  it("says when every campaign is older than 30 days (#166)", async () => {
    await renderFeed(campaigns.map((c) => ({ ...c, last_seen: "2020-01-01" })));
    expect(screen.getByText("No campaigns in the last 30 days.")).toBeInTheDocument();
    expect(screen.getByText(`Earlier (${campaigns.length})`)).toBeInTheDocument();
  });

  it("no Earlier section when every campaign is recent (#166)", async () => {
    await renderFeed();
    expect(screen.queryByText(/^Earlier/)).toBeNull();
  });

  it("marks a catalog-partner campaign brand (#166)", async () => {
    const [wolt, ...rest] = campaigns;
    await renderFeed([{ ...wolt!, brand_is_partner: true }, ...rest]);
    expect(within(card("Wolt")).getByText("Catalog partner")).toBeInTheDocument();
    expect(within(card("Vodafone")).queryByText("Catalog partner")).toBeNull();
  });

  it("marks roster creators in a mixed campaign, roster first (#166)", async () => {
    const [wolt, ...rest] = campaigns;
    const [first, second, ...others] = wolt!.creators;
    const mixed = {
      ...wolt!,
      creators: [{ ...first!, is_roster: false }, { ...second!, is_roster: true }, ...others],
    };
    await renderFeed([mixed, ...rest]);
    const w = within(card("Wolt"));
    expect(w.getByText(/· 1 roster creator$/)).toBeInTheDocument();
    const items = within(w.getByRole("list", { name: "Creators" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent(second!.name);
    expect(within(items[0]!).getByText("Roster")).toBeInTheDocument();
    expect(within(items[1]!).queryByText("Roster")).toBeNull();
  });

  it("no roster note when every creator is an outside creator (#166)", async () => {
    await renderFeed();
    expect(within(card("Wolt")).queryByText(/roster creator/)).toBeNull();
    expect(within(card("Wolt")).queryByText("Roster")).toBeNull();
  });

  it("calls io() before reading both lists", async () => {
    const order: string[] = [];
    io.mockImplementationOnce(async () => {
      order.push("io");
    });
    get.mockImplementation(async (path: string) => {
      order.push(path);
      return ok(
        path.endsWith("campaigns") ? campaigns : path.endsWith("leads") ? [] : opportunities,
      );
    });
    render(await RadarFeed());
    expect(order[0]).toBe("io");
    expect(order.slice(1).sort()).toEqual([
      "/api/radar/campaigns",
      "/api/radar/leads",
      "/api/radar/opportunities",
    ]);
  });

  it("nests each campaign's opportunities under it, the brand itself first, then competitors by score", async () => {
    await renderFeed();
    const wolt = within(card("Wolt"));
    const names = wolt.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(names).toEqual(["Wolt", "Glovo", "Bolt Food"]);
    const vodafone = within(card("Vodafone"));
    expect(vodafone.getByRole("heading", { level: 3, name: "Orange" })).toBeInTheDocument();
    expect(vodafone.getByRole("heading", { level: 3, name: "Digi" })).toBeInTheDocument();
  });

  it("labels the spend as an estimate and shows the views", async () => {
    await renderFeed();
    const wolt = within(card("Wolt"));
    expect(wolt.getByText("~€21,000 spend (estimate)")).toBeInTheDocument();
    expect(wolt.getByText("2.1M views")).toBeInTheDocument();
  });

  it("shows each opportunity's score and whether it advertises now", async () => {
    await renderFeed();
    const glovo = screen.getByRole("heading", { level: 3, name: "Glovo" }).closest("li")!;
    expect(within(glovo).getByRole("button", { name: "Why 76%" })).toBeInTheDocument();
    expect(within(glovo).getByText("Not advertising now")).toBeInTheDocument();
    const orange = screen.getByRole("heading", { level: 3, name: "Orange" }).closest("li")!;
    expect(within(orange).getByText("Active now")).toBeInTheDocument();
  });

  it("opens a campaign post's evidence", async () => {
    await renderFeed();
    const [first] = within(card("Wolt")).getAllByRole("button", { name: "Evidence" });
    await userEvent.click(first!);
    expect(await screen.findByRole("dialog", { name: "Wolt" })).toBeInTheDocument();
  });

  it("shows the load error when one list fails", async () => {
    answer({ "/api/radar/campaigns": ok(campaigns), "/api/radar/opportunities": fail });
    render(await RadarFeed());
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("keeps the campaigns when only the leads request fails", async () => {
    answer({
      "/api/radar/campaigns": ok(campaigns),
      "/api/radar/opportunities": ok(opportunities),
      "/api/radar/leads": fail,
    });
    render(await RadarFeed());
    expect(card("Wolt")).toBeInTheDocument();
    const leadsSection = within(screen.getByRole("region", { name: "Unconfirmed leads" }));
    expect(leadsSection.getByRole("alert")).toHaveTextContent(/Could not load the unconfirmed leads/);
  });

  it("shows unknown views and spend, never 0", async () => {
    const unknown = [
      {
        ...campaigns[0]!,
        total_views: null,
        est_spend_eur: null,
        creators: campaigns[0]!.creators.map((c) => ({ ...c, views: null })),
      },
    ];
    const opps = opportunities.map((o) => ({ ...o, est_budget_eur: null }));
    await renderFeed(unknown, opps);
    const wolt = within(card(campaigns[0]!.brand));
    expect(wolt.getAllByText("Views unknown").length).toBeGreaterThan(1);
    expect(wolt.getByText("Spend unknown")).toBeInTheDocument();
    expect(wolt.queryByText(/€0/)).toBeNull();
    expect(wolt.getAllByText("Budget unknown").length).toBeGreaterThan(0);
  });

  it("says when no campaigns are found", async () => {
    await renderFeed([], []);
    expect(screen.getByText("No campaigns found yet.")).toBeInTheDocument();
  });

  it("keeps an opportunity whose campaign is missing", async () => {
    const orphan = { ...opportunities[0]!, id: 50, campaign_id: 99, brand: "Tazz" };
    await renderFeed(campaigns, [...opportunities, orphan]);
    const other = screen.getByRole("region", { name: "Other opportunities" });
    expect(within(other).getByRole("heading", { level: 3, name: "Tazz" })).toBeInTheDocument();
  });

  it("the spend estimate shows its formula on hover", async () => {
    await renderFeed();
    const spend = within(card("Wolt")).getByText("~€21,000 spend (estimate)");
    await userEvent.hover(spend);
    expect(await screen.findByText(SPEND_FORMULA)).toBeInTheDocument();
  });

  it("the spend formula also shows on keyboard focus", async () => {
    await renderFeed();
    const spend = within(card("Wolt")).getByText("~€21,000 spend (estimate)");
    spend.focus();
    expect(spend).toHaveFocus();
    expect(await screen.findByText(SPEND_FORMULA)).toBeInTheDocument();
  });

  it("a partner campaign's opportunity shows the warning", async () => {
    const rival = opportunities.find((o) => o.kind === "competitor")!;
    const partner = { ...rival, campaign_brand_is_partner: true };
    await renderFeed(campaigns, [partner, ...opportunities.filter((o) => o.id !== rival.id)]);
    const li = screen.getByRole("heading", { level: 3, name: partner.brand }).closest("li")!;
    expect(
      within(li).getByText(
        `${partner.campaign_brand} is an ecosystem partner: pitching a competitor against them puts the partnership at risk.`,
      ),
    ).toBeInTheDocument();
  });

  it("no warning when no campaign brand is a partner", async () => {
    await renderFeed();
    expect(screen.queryByText(/ecosystem partner/)).toBeNull();
  });

  it("every opportunity has the Build button for its kind", async () => {
    await renderFeed();
    for (const o of opportunities) {
      const label = o.kind === "same_brand" ? "Build pitch" : "Build counter-campaign";
      expect(screen.getByRole("button", { name: `${label} for ${o.brand}` })).toBeInTheDocument();
    }
  });

  it("every opportunity has Write pitch next to its Build button (#37)", async () => {
    await renderFeed();
    for (const o of opportunities) {
      const li = within(screen.getByRole("heading", { level: 3, name: o.brand }).closest("li")!);
      const pitch = li.getByRole("button", { name: `Write pitch for ${o.brand}` });
      const build = li.getByRole("button", { name: new RegExp(`^Build .* for ${o.brand}$`) });
      expect(pitch.parentElement).toBe(build.parentElement);
    }
  });

  it("Write pitch asks for the card's campaign and brand (#37)", async () => {
    post.mockReturnValue(new Promise(() => {}));
    await renderFeed();
    const o = opportunities.find((x) => x.kind === "competitor")!;
    const li = within(screen.getByRole("heading", { level: 3, name: o.brand }).closest("li")!);
    await userEvent.click(li.getByRole("button", { name: `Write pitch for ${o.brand}` }));
    expect(await screen.findByText("Writing the pitch…")).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith(
      "/api/pitches",
      expect.objectContaining({ body: { campaign_id: o.campaign_id, brand: o.brand } }),
    );
  });

  it("a same_brand card says This brand, offers Build pitch and shows its contact", async () => {
    await renderFeed();
    const wolt = within(within(card("Wolt")).getByRole("heading", { level: 3, name: "Wolt" }).closest("li")!);
    expect(wolt.getByText("This brand")).toBeInTheDocument();
    expect(wolt.getByRole("button", { name: "Build pitch for Wolt" })).toBeInTheDocument();
    expect(wolt.getByText("press.ro@wolt.com")).toBeInTheDocument();
    const glovo = within(screen.getByRole("heading", { level: 3, name: "Glovo" }).closest("li")!);
    expect(glovo.getByText("Competitor")).toBeInTheDocument();
    expect(glovo.getByText("No contact found yet")).toBeInTheDocument();
  });

  it("a contacted brand's card says when and how (#160)", async () => {
    await renderFeed();
    const wolt = within(within(card("Wolt")).getByRole("heading", { level: 3, name: "Wolt" }).closest("li")!);
    expect(wolt.getByText("Contacted 2 days ago · Email")).toBeInTheDocument();
    const glovo = within(screen.getByRole("heading", { level: 3, name: "Glovo" }).closest("li")!);
    expect(glovo.queryByText(/^Contacted/)).toBeNull();
  });

  it("a story evidence item shows a Story badge and its platform", async () => {
    const [wolt, ...rest] = campaigns;
    const [first, ...others] = wolt!.evidence;
    const story = { ...first!, platform: "instagram", is_story: true };
    await renderFeed([{ ...wolt!, evidence: [story, ...others] }, ...rest], opportunities);
    const evidence = within(within(card("Wolt")).getByRole("region", { name: "Evidence" }));
    expect(evidence.getAllByText("Story")).toHaveLength(1);
    expect(evidence.getByText(/Instagram/)).toBeInTheDocument();
  });

  it("lists unconfirmed leads apart from campaigns, with no Build or pitch button", async () => {
    await renderFeed(campaigns, opportunities, leads);
    const section = within(screen.getByRole("region", { name: "Unconfirmed leads" }));
    const brand = leads[0]!.brand;
    const lead = section.getByRole("heading", { level: 3, name: brand }).closest("article")!;
    const card = within(lead);
    expect(card.getByText("Not confirmed: no paid label")).toBeInTheDocument();
    expect(card.getAllByText(/Story/).length).toBeGreaterThan(0);
    expect(card.getByText(leads[0]!.evidence[0]!.reason!)).toBeInTheDocument();
    const shots = card.getAllByRole("link", { name: /screenshot/i });
    expect(shots[0]).toHaveAttribute("href", leads[0]!.evidence[0]!.screenshot_url);
    expect(card.queryByRole("button", { name: /build|pitch/i })).toBeNull();
    expect(card.getByText("No contact found yet")).toBeInTheDocument();
    const second = within(section.getByRole("heading", { level: 3, name: leads[1]!.brand }).closest("article")!);
    expect(second.getByText(leads[1]!.contact!.value)).toBeInTheDocument();
  });

  it("shows leads even when no campaign is found", async () => {
    await renderFeed([], [], leads);
    expect(screen.queryByText("No campaigns found yet.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Unconfirmed leads" })).toBeInTheDocument();
  });

  it("marks estimated campaign views", async () => {
    const estimated = [{ ...campaigns[0]!, views_estimated: true }, ...campaigns.slice(1)];
    await renderFeed(estimated);
    expect(within(card(campaigns[0]!.brand)).getByText(/^~.* views \(estimate\)$/)).toBeInTheDocument();
    const creators = within(within(card(campaigns[0]!.brand)).getByRole("list", { name: "Creators" }));
    expect(creators.getAllByText(/^~.* views/).length).toBe(campaigns[0]!.creators.length);
  });

  it("focuses the campaign a wall item opened (#165)", async () => {
    answer({
      "/api/radar/campaigns": ok(campaigns),
      "/api/radar/opportunities": ok(opportunities),
      "/api/radar/leads": ok([]),
    });
    Element.prototype.scrollIntoView = vi.fn(); // jsdom has none
    render(await RadarFeed({ campaign: 2 }));
    const vodafone = card("Vodafone");
    expect(vodafone).toHaveAttribute("id", "campaign-2");
    expect(vodafone).toHaveAttribute("aria-current", "true");
    expect(document.activeElement).toBe(vodafone);
    const wolt = card("Wolt");
    expect(wolt).toHaveAttribute("id", "campaign-1");
    expect(wolt).not.toHaveAttribute("aria-current");
    expect(wolt).not.toHaveAttribute("tabindex");
  });
});
