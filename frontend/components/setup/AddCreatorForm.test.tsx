import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import type { CreatorSummary, Entity } from "@/lib/setup";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { AddCreatorForm } from "./AddCreatorForm";

afterEach(() => vi.clearAllMocks());

const ENTITIES: Entity[] = [{ id: 4, name: "Global Records", kind: "label" }];
const CREATED: CreatorSummary = {
  id: 9,
  name: "Irina Rimes",
  entity_id: 4,
  entity_name: "Global Records",
  is_roster: true,
  handles: { youtube_handle: "@irinarimes" },
  index_status: "pending",
  paid_exposures_count: 0,
  active_cooldowns_count: 0,
  is_premium: false,
  refused_categories: [],
  category_factors: {},
  platforms: [],
};

const field = (name: string) => screen.getByRole("textbox", { name });
const add = () => screen.getByRole("button", { name: /Add creator|Adding/ });

describe("AddCreatorForm", () => {
  it("has the four fields and keeps Add disabled until a name and a handle are set", async () => {
    render(<AddCreatorForm entities={ENTITIES} onAdded={vi.fn()} />);
    expect(screen.getByRole("combobox", { name: "Belongs to" })).toHaveValue("brand:4");
    expect(add()).toBeDisabled();
    await userEvent.type(field("Name"), "Irina Rimes");
    expect(add()).toBeDisabled();
    await userEvent.type(field("TikTok handle"), "@irina");
    expect(add()).toBeEnabled();
  });

  it("posts the creator, hands the pending row over, clears the fields and refreshes", async () => {
    post.mockResolvedValue({ data: CREATED, response: new Response(null, { status: 201 }) });
    const onAdded = vi.fn();
    render(<AddCreatorForm entities={ENTITIES} onAdded={onAdded} />);
    await userEvent.type(field("Name"), "Irina Rimes");
    await userEvent.type(field("YouTube handle"), "@irinarimes");
    await userEvent.click(add());
    expect(post).toHaveBeenCalledWith("/api/creators", {
      body: { name: "Irina Rimes", is_roster: true, entity_id: 4, youtube_handle: "@irinarimes" },
    });
    expect(onAdded).toHaveBeenCalledWith(CREATED);
    expect(field("Name")).toHaveValue("");
    expect(field("YouTube handle")).toHaveValue("");
    expect(screen.getByRole("combobox", { name: "Belongs to" })).toHaveValue("brand:4");
    expect(refresh).toHaveBeenCalledOnce();
  });

  it("sends one request while the add is pending", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<AddCreatorForm entities={ENTITIES} onAdded={vi.fn()} />);
    await userEvent.type(field("Name"), "Irina Rimes");
    await userEvent.type(field("YouTube handle"), "@irinarimes");
    await userEvent.click(add());
    expect(add()).toHaveTextContent("Adding…");
    expect(add()).toBeDisabled();
    await userEvent.click(add());
    expect(post).toHaveBeenCalledOnce();
  });

  it("shows the backend's reason and keeps the fields", async () => {
    post.mockRejectedValue(new ApiError(422, { detail: "No YouTube channel has the handle @nope" }));
    render(<AddCreatorForm entities={ENTITIES} onAdded={vi.fn()} />);
    await userEvent.type(field("Name"), "Nope");
    await userEvent.type(field("YouTube handle"), "@nope");
    await userEvent.click(add());
    expect(await screen.findByRole("alert")).toHaveTextContent("No YouTube channel has the handle @nope");
    expect(field("Name")).toHaveValue("Nope");
  });
});

describe("AddCreatorForm hint", () => {
  it("says a handle is needed, tied to the handle fields", () => {
    render(<AddCreatorForm entities={ENTITIES} onAdded={vi.fn()} />);
    expect(field("YouTube handle")).toHaveAccessibleDescription("Give a YouTube or TikTok handle, or both.");
    expect(field("TikTok handle")).toHaveAccessibleDescription("Give a YouTube or TikTok handle, or both.");
  });
});
