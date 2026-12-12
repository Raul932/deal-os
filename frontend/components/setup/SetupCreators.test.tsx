import { act, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CreatorSummary } from "@/lib/setup";

const get = vi.fn();
const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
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
    expect(item("Carla")).toHaveTextContent("Watchlist");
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
    expect(within(item("Carla")).queryByRole("button")).toBeNull();
  });
});
