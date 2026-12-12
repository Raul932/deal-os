import { Activity, useState } from "react";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../../contracts/mocks/vault_overview.json";
import type { TrackCandidate, VaultOverview } from "@/lib/vault";

const get = vi.fn();
const post = vi.fn();
const patch = vi.fn();
const del = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
    PATCH: (...args: unknown[]) => patch(...args),
    DELETE: (...args: unknown[]) => del(...args),
  },
}));

import { AssetForm } from "./AssetForm";

const { assets } = raw as VaultOverview;
const event = assets.find((a) => a.kind === "owned_event")!;

const ok = (data: unknown, status = 200) => Promise.resolve({ data, response: new Response(null, { status }) });
const conflict = (detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status: 409 }) });

const refused = (detail: unknown) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status: 422 }) });

const candidates: TrackCandidate[] = [
  {
    content_item_id: 2163,
    title: "DJ Project feat. Andia - Slabiciuni",
    artist: "DJ Project",
    views: 99985842,
    url: "https://www.youtube.com/watch?v=a",
  },
  {
    content_item_id: 2170,
    title: "Carla's Dreams x EMAA - N-aud",
    artist: "Carla's Dreams",
    views: 74455206,
    url: "https://www.youtube.com/watch?v=b",
  },
];

const save = () => screen.getByRole("button", { name: "Save asset" });
const nameField = () => screen.getByLabelText("Name");
const priceField = () => screen.getByLabelText("Price");

afterEach(() => vi.clearAllMocks());

describe("AssetForm", () => {
  it("keeps Save off until the name and the price are valid", async () => {
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Add an asset" })).toBeInTheDocument();
    expect(save()).toBeDisabled();
    await userEvent.type(priceField(), "0");
    expect(save()).toBeDisabled();
    await userEvent.type(nameField(), "NIBIRU");
    expect(save()).toBeDisabled();
    await userEvent.clear(priceField());
    await userEvent.type(priceField(), "20000");
    expect(save()).toBeEnabled();
    await userEvent.clear(nameField());
    await userEvent.type(nameField(), "   ");
    expect(save()).toBeDisabled();
  });

  it("saves an event with its partners and hands the saved asset back", async () => {
    const saved = { ...event, id: 9, name: "NIBIRU" };
    post.mockImplementation(() => ok(saved, 201));
    const onClose = vi.fn();
    render(<AssetForm open asset={null} onClose={onClose} />);
    await userEvent.type(nameField(), "NIBIRU");
    await userEvent.type(screen.getByLabelText("What the brand gets"), "Brand activation at the festival");
    await userEvent.type(priceField(), "20000");
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Partner brands" }), "KFC{Enter}");
    expect(screen.getByText("A competitor of a partner is never offered this event.")).toBeInTheDocument();
    await userEvent.click(save());
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/api/own-assets", {
      body: {
        kind: "owned_event",
        name: "NIBIRU",
        description: "Brand activation at the festival",
        price_eur: 20000,
        partners: ["KFC"],
      },
      signal: expect.any(AbortSignal),
    });
    expect(onClose).toHaveBeenCalledWith({ type: "saved", asset: saved });
  });

  it("shows the picker for a track, and a picked video sets the name and the video", async () => {
    get.mockImplementation(() => ok(candidates));
    post.mockImplementation(() => ok({ ...event, kind: "music_sync" }, 201));
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Catalog track" }));
    expect(screen.queryByRole("textbox", { name: "Add to Partner brands" })).toBeNull();
    expect(screen.getByText("Or type a name by hand for a track that is not indexed.")).toBeInTheDocument();

    const row = await screen.findByRole("button", { name: /Slabiciuni/ });
    expect(get).toHaveBeenCalledWith("/api/own-assets/track-candidates", {
      params: { query: { q: "" } },
      signal: expect.any(AbortSignal),
    });
    expect(row).toHaveTextContent("100.0M views");
    await userEvent.click(row);
    expect(row).toHaveAttribute("aria-pressed", "true");
    expect(nameField()).toHaveValue("DJ Project feat. Andia - Slabiciuni");

    await userEvent.type(priceField(), "8000");
    await userEvent.click(save());
    expect(post).toHaveBeenCalledWith("/api/own-assets", {
      body: {
        kind: "music_sync",
        name: "DJ Project feat. Andia - Slabiciuni",
        description: "",
        price_eur: 8000,
        partners: [],
        content_item_id: 2163,
      },
      signal: expect.any(AbortSignal),
    });
  });

  it("searches the label's videos with the typed query", async () => {
    get.mockImplementation(() => ok(candidates));
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Catalog track" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search the label's videos" }), "carla");
    await vi.waitFor(() =>
      expect(get).toHaveBeenLastCalledWith("/api/own-assets/track-candidates", {
        params: { query: { q: "carla" } },
        signal: expect.any(AbortSignal),
      }),
    );
  });

  it("saves a track typed by hand with no video", async () => {
    get.mockImplementation(() => ok([]));
    post.mockImplementation(() => ok({ ...event, kind: "music_sync" }, 201));
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Catalog track" }));
    await userEvent.type(nameField(), "Unreleased demo");
    await userEvent.type(priceField(), "3000");
    await userEvent.click(save());
    const body = (post.mock.calls[0]![1] as { body: Record<string, unknown> }).body;
    expect(body).not.toHaveProperty("content_item_id");
    expect(body).toMatchObject({ kind: "music_sync", name: "Unreleased demo", price_eur: 3000 });
  });

  it("edits only the changed fields and never sends the kind", async () => {
    patch.mockImplementation(() => ok({ ...event, price_eur: 26000 }));
    const onClose = vi.fn();
    render(<AssetForm open asset={event} onClose={onClose} />);
    expect(screen.getByRole("heading", { name: "Edit Beach, Please! (mock)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Catalog track" })).toBeNull();
    expect(nameField()).toHaveValue("Beach, Please! (mock)");
    await userEvent.clear(priceField());
    await userEvent.type(priceField(), "26000");
    await userEvent.click(screen.getByRole("button", { name: "Remove Lidl" }));
    await userEvent.click(save());
    expect(patch).toHaveBeenCalledWith("/api/own-assets/{asset_id}", {
      params: { path: { asset_id: event.id } },
      body: { price_eur: 26000, partners: ["Coca-Cola", "eMAG"] },
      signal: expect.any(AbortSignal),
    });
    expect(onClose).toHaveBeenCalledWith({ type: "saved", asset: { ...event, price_eur: 26000 } });
  });

  it("closes without a request when nothing changed", async () => {
    const onClose = vi.fn();
    render(<AssetForm open asset={event} onClose={onClose} />);
    await userEvent.click(save());
    expect(patch).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledWith(null);
  });

  it("shows the backend's error and stays open", async () => {
    post.mockImplementation(() => conflict("That track is already in the Vault"));
    const onClose = vi.fn();
    render(<AssetForm open asset={null} onClose={onClose} />);
    await userEvent.type(nameField(), "NIBIRU");
    await userEvent.type(priceField(), "20000");
    await userEvent.click(save());
    expect(await screen.findByRole("alert")).toHaveTextContent("That track is already in the Vault");
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Add an asset" })).toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it("names the deals an asset is in and what it drops out of when asking to delete", async () => {
    const inThree = { ...event, deals: [...event.deals, ...event.deals, ...event.deals] };
    const { unmount } = render(<AssetForm open asset={inThree} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete asset" }));
    expect(screen.getByText(/It is in 3 deals: they keep it\. It will no longer be offered or shown under the scenes it fits\./)).toBeInTheDocument();
    unmount();
    render(<AssetForm open asset={{ ...event, deals: [] }} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete asset" }));
    expect(screen.getByText(/It is in no deal yet\. It will no longer be offered/)).toBeInTheDocument();
  });

  it("shows a price 422 at the Price field, with readable reasons for a list of details", async () => {
    post.mockImplementationOnce(() =>
      refused([{ loc: ["body", "price_eur"], msg: "Input should be greater than 0", type: "greater_than" }]),
    );
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.type(nameField(), "NIBIRU");
    await userEvent.type(priceField(), "20000");
    await userEvent.click(save());
    const message = await screen.findByText("The price must be above €0 and at most €1,000,000.");
    expect(priceField()).toHaveAttribute("aria-invalid", "true");
    expect(priceField()).toHaveAccessibleDescription(message.textContent!);
    expect(screen.queryByRole("alert")).toBeNull();

    post.mockImplementationOnce(() => refused("price_eur must be at least 0.01"));
    await userEvent.click(save());
    expect(await screen.findByText("price_eur must be at least 0.01")).toBeInTheDocument();
    await userEvent.type(priceField(), "1");
    expect(priceField()).not.toHaveAttribute("aria-invalid");
  });

  it("keeps a 422 about another field in the general alert", async () => {
    post.mockImplementation(() => refused("Name must not be empty"));
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.type(nameField(), "NIBIRU");
    await userEvent.type(priceField(), "20000");
    await userEvent.click(save());
    expect(await screen.findByRole("alert")).toHaveTextContent("Name must not be empty");
    expect(priceField()).not.toHaveAttribute("aria-invalid");
  });

  it("lists a video with unknown views as 'views unknown', never null or 0", async () => {
    get.mockImplementation(() => ok([{ ...candidates[0]!, views: null }]));
    render(<AssetForm open asset={null} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Catalog track" }));
    const row = await screen.findByRole("button", { name: /Slabiciuni/ });
    expect(row).toHaveTextContent("views unknown");
    expect(row).not.toHaveTextContent(/null|\b0 views/);
    expect(screen.getByRole("searchbox", { name: "Search the label's videos" })).toHaveAttribute(
      "placeholder",
      "Search by video title",
    );
  });

  it("is not stuck on Saving when the screen is hidden during a save", async () => {
    let release: (v: unknown) => void = () => {};
    post.mockImplementation(
      () => new Promise((resolve) => {
        release = resolve;
      }),
    );
    function Harness() {
      const [show, setShow] = useState(true);
      return (
        <>
          <button onClick={() => setShow((v) => !v)}>toggle</button>
          <Activity mode={show ? "visible" : "hidden"}>
            <AssetForm open asset={null} onClose={vi.fn()} />
          </Activity>
        </>
      );
    }
    render(<Harness />);
    await userEvent.type(nameField(), "NIBIRU");
    await userEvent.type(priceField(), "20000");
    await userEvent.click(save());
    expect(screen.getByRole("button", { name: "Saving…" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "toggle", hidden: true }));
    await act(async () => release(ok({ ...event, id: 9 }, 201)));
    await userEvent.click(screen.getByRole("button", { name: "toggle", hidden: true }));
    expect(save()).toBeEnabled();
    expect(nameField()).toBeEnabled();
  });

  it("deletes only after the confirmation", async () => {
    del.mockImplementation(() => ok(undefined, 204));
    const onClose = vi.fn();
    render(<AssetForm open asset={event} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete asset" }));
    expect(del).not.toHaveBeenCalled();
    const confirm = screen.getByText("Delete Beach, Please! (mock)? It is in 1 deal: they keep it. It will no longer be offered or shown under the scenes it fits.").parentElement!;
    await userEvent.click(within(confirm).getByRole("button", { name: "Keep it" }));
    expect(del).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Delete asset" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(del).toHaveBeenCalledWith("/api/own-assets/{asset_id}", {
      params: { path: { asset_id: event.id } },
      signal: expect.any(AbortSignal),
    });
    expect(onClose).toHaveBeenCalledWith({ type: "deleted", name: "Beach, Please! (mock)" });
  });
});
