import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import creatorsFixture from "../../../contracts/mocks/creators.json";
import entitiesFixture from "../../../contracts/mocks/entities.json";
import type { CreatorSummary } from "@/lib/creators";
import type { Entity } from "@/lib/setup";
import { RunError, type RunEvent } from "@/lib/sse";
import { ScriptIntake } from "./ScriptIntake";

const post = vi.fn();
const push = vi.fn();
const streamRun = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args) } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/sse", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/sse")>();
  return { ...actual, streamRun: (...args: unknown[]) => streamRun(...args) };
});

const ENTITIES = entitiesFixture as Entity[];
const ROSTER = (creatorsFixture as CreatorSummary[]).filter((c) => c.is_roster).slice(0, 2);
const [FIRST, SECOND] = ROSTER;
const SCRIPT = new File(["INT. PLAJA - ZI"], "weekend_la_mare.txt", { type: "text/plain" });

function ok<T>(data: T) {
  return Promise.resolve({ data, response: new Response(null, { status: 201 }) });
}
function fail(status: number, error: unknown) {
  return Promise.resolve({ error, response: new Response(null, { status }) });
}

beforeEach(() => {
  post.mockImplementation(() => ok({ production_id: 42 }));
  streamRun.mockImplementation(async (_path: string, options: { onEvent: (e: RunEvent) => void }) => {
    options.onEvent({ step: "split_scenes", status: "done", detail: "Finished split scenes", result_id: null });
    return 1; // the stub's result_id
  });
});
afterEach(() => vi.clearAllMocks());

const analyze = () => screen.getByRole("button", { name: /^(Analyze|Uploading…|Analyzing)$/ });

async function fill() {
  await userEvent.upload(screen.getByLabelText("Script file"), SCRIPT);
  await userEvent.click(screen.getByRole("button", { name: "Film" }));
  await userEvent.type(screen.getByLabelText("Budget (€)"), "250000");
}

describe("ScriptIntake: the form", () => {
  it("lists the types, own brands and roster", () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    for (const name of ["Film", "YouTube show", "Music video"]) {
      expect(screen.getByRole("button", { name })).toHaveAttribute("aria-pressed", "false");
    }
    const madeBy = screen.getByLabelText("Made by");
    expect(madeBy).toHaveValue("3");
    expect(screen.getByRole("option", { name: "Vidra Productions · Production company" })).toBeInTheDocument();
    for (const creator of ROSTER) {
      expect(screen.getByRole("button", { name: creator.name })).toHaveAttribute("aria-pressed", "false");
    }
  });

  it("keeps Analyze disabled until the form is complete", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    expect(analyze()).toBeDisabled();
    expect(analyze()).toHaveAccessibleDescription("Add a script, a title, the type and the budget to analyze.");
    await fill();
    expect(analyze()).toBeEnabled();
    expect(screen.queryByText(/to analyze\.$/)).toBeNull();
  });

  it("fills the title from the file name", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await userEvent.upload(screen.getByLabelText("Script file"), SCRIPT);
    expect(screen.getByLabelText("Title")).toHaveValue("weekend la mare");
  });

  it("clears a title filled from a removed file, so the next file names it", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await userEvent.upload(screen.getByLabelText("Script file"), new File(["x"], "old_draft.txt", { type: "text/plain" }));
    expect(screen.getByLabelText("Title")).toHaveValue("old draft");
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(screen.getByLabelText("Title")).toHaveValue("");
    await userEvent.upload(screen.getByLabelText("Script file"), SCRIPT);
    expect(screen.getByLabelText("Title")).toHaveValue("weekend la mare");
  });

  it("keeps a typed title after Remove", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await userEvent.upload(screen.getByLabelText("Script file"), SCRIPT);
    await userEvent.clear(screen.getByLabelText("Title"));
    await userEvent.type(screen.getByLabelText("Title"), "My film");
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(screen.getByLabelText("Title")).toHaveValue("My film");
  });

  it("points to Setup when there are no own brands or roster creators", () => {
    render(<ScriptIntake entities={[]} roster={[]} />);
    expect(screen.getByRole("link", { name: "Add an own brand in Setup" })).toHaveAttribute("href", "/setup");
    expect(screen.getByRole("link", { name: /No roster creators yet/ })).toHaveAttribute("href", "/setup");
  });
});

describe("ScriptIntake: Analyze", () => {
  it("uploads, streams and opens the production", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.click(screen.getByRole("button", { name: FIRST.name }));
    await userEvent.click(screen.getByRole("button", { name: SECOND.name }));
    expect(screen.getByRole("button", { name: FIRST.name })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(analyze());

    await waitFor(() => expect(push).toHaveBeenCalledWith("/script-to-sponsors/42"));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][0]).toBe("/api/productions");
    const data = (post.mock.calls[0][1] as { bodySerializer: () => FormData }).bodySerializer();
    expect(data.get("file")).toBe(SCRIPT);
    expect(data.get("type")).toBe("film");
    expect(data.get("budget_eur")).toBe("250000");
    expect(data.get("entity_id")).toBe("3");
    expect(JSON.parse(data.get("cast") as string)).toEqual([
      { creator_id: FIRST.id },
      { creator_id: SECOND.id },
    ]);
    expect(streamRun).toHaveBeenCalledWith(
      "/api/productions/{production_id}/analyze",
      expect.objectContaining({ params: { path: { production_id: 42 } } }),
    );
    expect(screen.getByText("Finished split scenes")).toBeInTheDocument();
  });

  it("shows the backend's reason and keeps the values on a failed upload", async () => {
    post.mockImplementation(() => fail(415, { detail: "The file is neither a readable PDF nor UTF-8 text" }));
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.click(analyze());

    expect(await screen.findByRole("alert")).toHaveTextContent("The file is neither a readable PDF nor UTF-8 text");
    expect(screen.getByLabelText("Title")).toHaveValue("weekend la mare");
    expect(screen.getByRole("button", { name: "Film" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Budget (€)")).toHaveValue(250000);
    expect(analyze()).toBeEnabled();
    expect(streamRun).not.toHaveBeenCalled();
  });

  it("unlocks after a failed analysis", async () => {
    streamRun.mockRejectedValue(new RunError("Scene split failed"));
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.click(analyze());

    expect(await screen.findByRole("alert")).toHaveTextContent("Scene split failed");
    expect(analyze()).toBeEnabled();
    expect(push).not.toHaveBeenCalled();
  });

  it("uploads once on a double click", async () => {
    render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.dblClick(analyze());
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("aborts the upload when the page is left mid-upload", async () => {
    let signal: AbortSignal | undefined;
    post.mockImplementation(
      (_path: string, options: { signal: AbortSignal }) =>
        new Promise(() => {
          signal = options.signal;
        }),
    );
    const { unmount } = render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.click(analyze());
    await waitFor(() => expect(signal).toBeDefined());
    expect(signal?.aborted).toBe(false);
    unmount();
    expect(signal?.aborted).toBe(true);
  });

  it("aborts the stream and does not navigate after unmount", async () => {
    let signal: AbortSignal | undefined;
    let finish: (id: number) => void = () => {};
    streamRun.mockImplementation(
      (_path: string, options: { signal: AbortSignal }) =>
        new Promise<number>((resolve) => {
          signal = options.signal;
          finish = resolve;
        }),
    );
    const { unmount } = render(<ScriptIntake entities={ENTITIES} roster={ROSTER} />);
    await fill();
    await userEvent.click(analyze());
    await waitFor(() => expect(signal).toBeDefined());

    unmount();
    expect(signal?.aborted).toBe(true);
    finish(1);
    await Promise.resolve();
    expect(push).not.toHaveBeenCalled();
  });
});
