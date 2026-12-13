import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, BackendUnreachableError } from "@/lib/api";
import type { CreatorPricing } from "@/lib/creator-pricing";
import type { CreatorProfile } from "@/lib/creators";
import type { CreatorSummary } from "@/lib/setup";

const get = vi.fn();
const post = vi.fn();
const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PATCH: (...args: unknown[]) => patch(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

let added: ((c: CreatorSummary) => void) | undefined;
vi.mock("./AddCreatorForm", () => ({
  AddCreatorForm: ({ onAdded }: { onAdded: (c: CreatorSummary) => void }) => {
    added = onAdded;
    return null;
  },
}));

import { SetupCreators } from "./SetupCreators";

afterEach(() => vi.clearAllMocks());

function row(
  id: number,
  index_status: CreatorSummary["index_status"],
  extra: Partial<CreatorSummary> = {},
): CreatorSummary {
  return {
    id,
    name: `Creator ${id}`,
    is_roster: true,
    handles: {},
    index_status,
    paid_exposures_count: 0,
    active_cooldowns_count: 0,
    is_premium: false,
    refused_categories: [],
    category_factors: {},
    platforms: [],
    ...extra,
  };
}

const item = (name: string) => screen.getByText(name).closest("li") as HTMLElement;

describe("SetupCreators", () => {
  it("shows an added creator at once as waiting", () => {
    render(<SetupCreators initial={[]} entities={[]} />);
    expect(screen.getByText("No creators yet. Add one above or import a CSV.")).toBeInTheDocument();
    act(() => added?.(row(9, "pending", { name: "Irina Rimes" })));
    expect(item("Irina Rimes")).toHaveTextContent("Waiting");
  });

  it("says who each creator belongs to and lists the handles that are set", () => {
    render(
      <SetupCreators
        initial={[
          row(1, "ready", {
            name: "Ana",
            entity_name: "Global Records",
            handles: { youtube_handle: "@ana", tiktok_handle: "@ana.tt" },
          }),
          row(2, "ready", { name: "Bogdan" }),
          row(3, "ready", { name: "Carla", is_roster: false }),
        ]}
        entities={[]}
      />,
    );
    expect(item("Ana")).toHaveTextContent("Roster · Global Records");
    expect(item("Ana")).toHaveTextContent("@ana");
    expect(item("Ana")).toHaveTextContent("@ana.tt");
    expect(item("Bogdan")).toHaveTextContent("Roster");
    expect(item("Carla")).toHaveTextContent("Market creator");
  });

  it("names each status in words, with Retry only on a failed creator", () => {
    render(
      <SetupCreators
        initial={[
          row(1, "pending", { name: "Ana" }),
          row(2, "indexing", { name: "Bogdan" }),
          row(3, "ready", { name: "Carla" }),
          row(4, "failed", { name: "Dan", index_error: "No YouTube channel has the handle @dan" }),
          row(5, "failed", { name: "Elena" }),
        ]}
        entities={[]}
      />,
    );
    expect(item("Ana")).toHaveTextContent("Waiting");
    expect(item("Bogdan")).toHaveTextContent("Indexing…");
    expect(item("Carla")).toHaveTextContent("Ready");
    expect(item("Dan")).toHaveTextContent("Failed");
    expect(item("Dan")).toHaveTextContent("No YouTube channel has the handle @dan");
    expect(item("Elena")).toHaveTextContent("Indexing failed.");
    expect(within(item("Dan")).getByRole("button", { name: "Retry Dan" })).toBeInTheDocument();
    expect(within(item("Carla")).queryByRole("button", { name: /Retry/ })).toBeNull();
  });
});

describe("SetupCreators live status", () => {
  const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });

  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  async function tick(ms = 2000) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  }

  it("updates the status on screen and refreshes the page once when indexing ends", async () => {
    get
      .mockImplementationOnce(() => ok([row(1, "indexing", { name: "Ana" })]))
      .mockImplementationOnce(() => ok([row(1, "ready", { name: "Ana" })]));
    render(<SetupCreators initial={[row(1, "pending", { name: "Ana" })]} entities={[]} />);
    await tick();
    expect(item("Ana")).toHaveTextContent("Indexing…");
    await tick();
    expect(item("Ana")).toHaveTextContent("Ready");
    await tick(10_000);
    expect(get).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("says it can't check after three failed polls and keeps the rows", async () => {
    get.mockRejectedValue(new BackendUnreachableError(new TypeError("fetch failed")));
    render(<SetupCreators initial={[row(1, "indexing", { name: "Ana" })]} entities={[]} />);
    await tick(14_000);
    expect(screen.getByText("Can't check the indexing status. Retrying…")).toBeInTheDocument();
    expect(item("Ana")).toHaveTextContent("Indexing…");
  });

  it("retries a failed creator once and resumes polling", async () => {
    let answer: (v: unknown) => void = () => {};
    post.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    get.mockImplementation(() => ok([row(4, "indexing", { name: "Dan" })]));
    render(<SetupCreators initial={[row(4, "failed", { name: "Dan", index_error: "boom" })]} entities={[]} />);
    const retry = within(item("Dan")).getByRole("button", { name: "Retry Dan" });
    act(() => retry.click());
    expect(retry).toBeDisabled();
    act(() => retry.click());
    expect(post).toHaveBeenCalledOnce();
    expect(post).toHaveBeenCalledWith("/api/creators/{creator_id}/reindex", {
      params: { path: { creator_id: 4 } },
    });
    await act(async () => answer({ data: row(4, "pending", { name: "Dan" }), response: new Response(null, { status: 200 }) }));
    expect(item("Dan")).toHaveTextContent("Waiting");
    await tick();
    expect(item("Dan")).toHaveTextContent("Indexing…");
  });

  it("lets a second creator be retried while the first retry is in flight", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(
      <SetupCreators
        initial={[row(1, "failed", { name: "Ana" }), row(2, "failed", { name: "Bob" })]}
        entities={[]}
      />,
    );
    act(() => within(item("Ana")).getByRole("button", { name: "Retry Ana" }).click());
    act(() => within(item("Bob")).getByRole("button", { name: "Retry Bob" }).click());
    expect(post).toHaveBeenCalledTimes(2);
    expect(post).toHaveBeenLastCalledWith("/api/creators/{creator_id}/reindex", {
      params: { path: { creator_id: 2 } },
    });
  });

  it("keeps a retried row when a poll that started earlier answers late", async () => {
    vi.useFakeTimers();
    try {
      let late: (v: unknown) => void = () => {};
      get.mockReturnValueOnce(new Promise((resolve) => (late = resolve)));
      post.mockImplementation(() => ok(row(2, "pending", { name: "Bob" })));
      render(
        <SetupCreators
          initial={[row(1, "indexing", { name: "Ana" }), row(2, "failed", { name: "Bob" })]}
          entities={[]}
        />,
      );
      await tick(); // the poll starts and hangs
      await act(async () => within(item("Bob")).getByRole("button", { name: "Retry Bob" }).click());
      expect(item("Bob")).toHaveTextContent("Waiting");
      // The old answer still has Bob failed and Ana ready: it must be dropped.
      await act(async () =>
        late({
          data: [row(1, "ready", { name: "Ana" }), row(2, "failed", { name: "Bob" })],
          response: new Response(null, { status: 200 }),
        }),
      );
      expect(item("Bob")).toHaveTextContent("Waiting");
      expect(item("Ana")).toHaveTextContent("Indexing…");
      expect(refresh).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows why a retry was refused under the row", async () => {
    post.mockRejectedValue(new ApiError(409, { detail: "Dan is already indexing" }));
    render(<SetupCreators initial={[row(4, "failed", { name: "Dan" })]} entities={[]} />);
    await act(async () => within(item("Dan")).getByRole("button", { name: "Retry Dan" }).click());
    expect(item("Dan")).toHaveTextContent("Dan is already indexing");
  });
});

describe("SetupCreators import", () => {
  it("offers a creator CSV import", () => {
    render(<SetupCreators initial={[]} entities={[]} />);
    expect(screen.getByRole("button", { name: "Import creators from CSV" })).toBeInTheDocument();
  });
});

describe("SetupCreators pricing editor", () => {
  const INNA = row(3, "ready", {
    name: "INNA",
    is_premium: true,
    base_fee_eur: 25000,
    category_factors: { betting: 5 },
  });
  const pricing: CreatorPricing = {
    mode: "premium",
    base_eur: 25000,
    cpm_eur: null,
    tier_cpm_eur: 14,
    other_factor: 1,
    partner_factor: 0.9,
    listed: [
      { category: "beer", default_factor: 1.4, own_factor: null, refused: false, price_eur: 35000 },
      { category: "betting", default_factor: 1.8, own_factor: 5, refused: false, price_eur: 125000 },
    ],
    categories: ["beer", "betting", "cars"],
  };
  const profile = {
    creator: INNA,
    metrics: { median_views_10: null, comments_to_views: null, posts_per_week: null, content_items_count: 0 },
    exposures: [],
    watch_reasons: [],
    cooldowns: [],
    pricing,
  } as unknown as CreatorProfile;
  const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
  const innaRow = () => screen.getByLabelText("Edit INNA").closest("li") as HTMLElement;

  function serveProfile() {
    get.mockImplementation((path: string) =>
      path === "/api/creators/{creator_id}" ? ok(profile) : ok([INNA]),
    );
  }

  it("shows the pricing summary on the row", () => {
    render(<SetupCreators initial={[INNA]} entities={[]} />);
    expect(innaRow()).toHaveTextContent("Base fee €25,000 · Betting × 5");
  });

  it("says it is loading, then shows the Pricing table and the details button", async () => {
    let answer: (v: unknown) => void = () => {};
    get.mockImplementation((path: string) =>
      path === "/api/creators/{creator_id}" ? new Promise((resolve) => (answer = resolve)) : ok([INNA]),
    );
    render(<SetupCreators initial={[INNA]} entities={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit INNA" }));
    const sheet = await screen.findByRole("dialog");
    expect(within(sheet).getByRole("heading", { name: "INNA" })).toBeInTheDocument();
    expect(sheet).toHaveTextContent("Loading pricing…");
    expect(get).toHaveBeenCalledWith("/api/creators/{creator_id}", { params: { path: { creator_id: 3 } } });
    await act(async () => answer({ data: profile, response: new Response(null, { status: 200 }) }));
    expect(within(sheet).getByRole("rowheader", { name: "Betting" })).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Edit details" })).toBeInTheDocument();
    expect(sheet).not.toHaveTextContent("Loading pricing…");
  });

  it("updates the row's summary when the pricing is saved in the sheet", async () => {
    serveProfile();
    post.mockReturnValue(new Promise(() => {})); // the editor's live preview
    patch.mockImplementation(() =>
      ok({ ...INNA, category_factors: {}, refused_categories: ["betting"] }),
    );
    render(<SetupCreators initial={[INNA]} entities={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit INNA" }));
    const sheet = await screen.findByRole("dialog");
    const betting = await within(sheet).findByRole("group", { name: "Rule for Betting" });
    await userEvent.click(within(betting).getByRole("button", { name: "Never" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Save changes" }));
    expect(patch).toHaveBeenCalledWith(
      "/api/creators/{creator_id}",
      expect.objectContaining({ params: { path: { creator_id: 3 } } }),
    );
    expect(await within(sheet).findByRole("status")).toHaveTextContent("Saved.");
    expect(innaRow()).toHaveTextContent("Base fee €25,000 · never betting");
  });

  it("shows why the profile could not be loaded", async () => {
    get.mockImplementation((path: string) =>
      path === "/api/creators/{creator_id}"
        ? Promise.reject(new BackendUnreachableError(new TypeError("fetch failed")))
        : ok([INNA]),
    );
    render(<SetupCreators initial={[INNA]} entities={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit INNA" }));
    const sheet = await screen.findByRole("dialog");
    expect(await within(sheet).findByRole("alert")).toHaveTextContent("Can't reach the backend");
    expect(within(sheet).queryByRole("table")).toBeNull();
  });
});

describe("SetupCreators handles", () => {
  it("shows the same handle on YouTube and TikTok twice without a key clash", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <SetupCreators
        initial={[row(1, "ready", { name: "INNA", handles: { youtube_handle: "@inna", tiktok_handle: "@inna" } })]}
        entities={[]}
      />,
    );
    expect(item("INNA").textContent?.match(/@inna/g)).toHaveLength(2);
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
  });
});
