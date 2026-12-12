import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Activity, StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { OwnAsset, VaultOverview } from "@/lib/vault";

const post = vi.fn();
const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    POST: (...args: unknown[]) => post(...args),
    PATCH: (...args: unknown[]) => patch(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { TrackTheme } from "./TrackTheme";

const track = (raw as VaultOverview).assets.find((a) => a.kind === "music_sync")!;
const CATEGORIES = ["telecom", "soft_drinks", "beer"];
const path = { params: { path: { asset_id: track.id } }, signal: expect.any(AbortSignal) };

const ok = (data: unknown) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });
const failed = (status: number, detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status }) });
const unread: OwnAsset = { ...track, theme: null, categories: [], category_reasons: {}, categories_source: "none" };

afterEach(() => vi.clearAllMocks());

const chips = () =>
  within(screen.getByRole("list", { name: "Categories it suits" }))
    .getAllByRole("listitem")
    .map((li) => li.firstChild?.textContent);

describe("TrackTheme", () => {
  it("shows the theme and one chip per category with its reason", () => {
    render(<TrackTheme asset={track} categories={CATEGORIES} />);
    expect(screen.getByText(track.theme!)).toBeInTheDocument();
    expect(chips()).toEqual(["Soft drinks", "Telecom"]);
    expect(screen.getByText(track.category_reasons.soft_drinks!)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the song again" })).toBeInTheDocument();
    expect(screen.queryByText(/Based on the title only/)).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it("saves the other categories when one is removed", async () => {
    patch.mockImplementation(() => ok({ ...track, categories: ["telecom"], categories_source: "user" }));
    render(<TrackTheme asset={track} categories={CATEGORIES} />);
    await userEvent.click(screen.getByRole("button", { name: "Remove Soft drinks" }));
    expect(patch).toHaveBeenCalledTimes(1);
    expect(patch).toHaveBeenCalledWith("/api/own-assets/{asset_id}", { ...path, body: { categories: ["telecom"] } });
    expect(chips()).toEqual(["Telecom"]);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("saves both categories plus the one added", async () => {
    patch.mockImplementation(() => ok({ ...track, categories: ["soft_drinks", "telecom", "beer"] }));
    render(<TrackTheme asset={track} categories={CATEGORIES} />);
    const add = screen.getByRole("combobox", { name: "Add a category" });
    expect(within(add).getAllByRole("option").map((o) => o.textContent)).toEqual(["Add a category", "Beer"]);
    await userEvent.selectOptions(add, "beer");
    expect(patch).toHaveBeenCalledWith("/api/own-assets/{asset_id}", {
      ...path,
      body: { categories: ["soft_drinks", "telecom", "beer"] },
    });
  });

  it("reads a track just added once, saying so while it runs", async () => {
    let answer: (value: unknown) => void = () => {};
    post.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    render(<TrackTheme asset={unread} categories={CATEGORIES} autoRead />);
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/own-assets/{asset_id}/read", path);
    expect(screen.getByText("Reading the song…")).toBeInTheDocument();
    answer({ data: track, response: new Response(null, { status: 200 }) });
    expect(await screen.findByText(track.theme!)).toBeInTheDocument();
    expect(chips()).toEqual(["Soft drinks", "Telecom"]);
  });

  it("does not read on its own without autoRead, or a track already read", () => {
    const { unmount } = render(<TrackTheme asset={unread} categories={CATEGORIES} />);
    expect(screen.getByText("Not read yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the song" })).toBeInTheDocument();
    unmount();
    render(<TrackTheme asset={track} categories={CATEGORIES} autoRead />);
    expect(post).not.toHaveBeenCalled();
  });

  it("shows the backend's error on a failed reading and keeps the chips", async () => {
    post.mockImplementation(() => failed(502, "The model failed twice"));
    render(<TrackTheme asset={track} categories={CATEGORIES} />);
    await userEvent.click(screen.getByRole("button", { name: "Read the song again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The model failed twice");
    expect(chips()).toEqual(["Soft drinks", "Telecom"]);
    expect(screen.getByText(track.theme!)).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("says when the reading rests on the title only", () => {
    render(<TrackTheme asset={{ ...track, categories_source: "title" }} categories={CATEGORIES} />);
    expect(screen.getByText(/Based on the title only/)).toBeInTheDocument();
  });

  it("still reads a new track when React runs the effect twice (StrictMode)", async () => {
    post.mockImplementation(() => ok(track));
    render(
      <StrictMode>
        <TrackTheme asset={unread} categories={CATEGORIES} autoRead />
      </StrictMode>,
    );
    expect(await screen.findByText(track.theme!)).toBeInTheDocument();
    expect(screen.queryByText("Reading the song…")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the song again" })).toBeEnabled();
  });

  it("does not stay on 'Reading the song…' when hidden and shown again (Activity)", async () => {
    let calls = 0;
    post.mockImplementation(() => (++calls === 1 ? new Promise(() => {}) : ok(track)));
    const view = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <TrackTheme asset={unread} categories={CATEGORIES} autoRead />
      </Activity>
    );
    const { rerender } = render(view("visible"));
    expect(screen.getByText("Reading the song…")).toBeInTheDocument();
    rerender(view("hidden"));
    rerender(view("visible"));
    expect(await screen.findByText(track.theme!)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the song again" })).toBeEnabled();
  });

  it("ends the automatic read after a failure: the error, Try again, and onAutoRead once", async () => {
    post.mockImplementation(() => failed(502, "The model failed twice"));
    const onAutoRead = vi.fn();
    render(<TrackTheme asset={unread} categories={CATEGORIES} autoRead onAutoRead={onAutoRead} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The model failed twice");
    expect(onAutoRead).toHaveBeenCalledTimes(1);
    post.mockImplementation(() => ok(track));
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(track.theme!)).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(2);
    expect(onAutoRead).toHaveBeenCalledTimes(1);
  });
});
