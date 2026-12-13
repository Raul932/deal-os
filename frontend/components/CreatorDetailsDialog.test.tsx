import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import type { CreatorSummary, Entity } from "@/lib/setup";

const patch = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { CreatorDetailsDialog, HANDLES_NOTE } from "./CreatorDetailsDialog";

afterEach(() => vi.clearAllMocks());

const ENTITIES: Entity[] = [
  { id: 1, name: "Global Records", kind: "label" },
  { id: 2, name: "Cat Music", kind: "label" },
];

const INNA: CreatorSummary = {
  id: 3,
  name: "INNA",
  entity_id: 1,
  entity_name: "Global Records",
  is_roster: true,
  handles: { youtube_handle: "@inna" },
  index_status: "ready",
  paid_exposures_count: 0,
  active_cooldowns_count: 0,
  is_premium: false,
  refused_categories: [],
  category_factors: {},
  platforms: [],
};

const ok = (data: CreatorSummary) => Promise.resolve({ data, response: new Response(null, { status: 200 }) });

async function open(onSaved?: (c: CreatorSummary) => void) {
  render(<CreatorDetailsDialog creator={INNA} entities={ENTITIES} onSaved={onSaved} />);
  await userEvent.click(screen.getByRole("button", { name: "Edit details" }));
  return screen.findByRole("dialog");
}

const nameField = () => screen.getByRole("textbox", { name: "Name" });
const agency = () => screen.getByRole("combobox", { name: "Agency" });
const saveButton = () => screen.getByRole("button", { name: "Save details" });

describe("CreatorDetailsDialog", () => {
  it("opens with the creator's values and the note on handles", async () => {
    const dialog = await open();
    expect(nameField()).toHaveValue("INNA");
    expect(agency()).toHaveValue("1");
    expect(screen.getByRole("button", { name: "Roster" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Market creator" })).toHaveAttribute("aria-pressed", "false");
    expect(dialog).toHaveTextContent(HANDLES_NOTE);
    expect(saveButton()).toBeDisabled();
  });

  it("sends only the changed name, then closes, reports and refreshes", async () => {
    const onSaved = vi.fn();
    patch.mockImplementation(() => ok({ ...INNA, name: "INNA Official" }));
    await open(onSaved);
    await userEvent.clear(nameField());
    await userEvent.type(nameField(), "INNA Official");
    await userEvent.click(saveButton());
    expect(patch).toHaveBeenCalledWith("/api/creators/{creator_id}", {
      params: { path: { creator_id: 3 } },
      body: { name: "INNA Official" },
    });
    expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ name: "INNA Official" }));
    expect(refresh).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("sends entity_id null for No agency", async () => {
    patch.mockImplementation(() => ok({ ...INNA, entity_id: null, entity_name: null }));
    await open();
    await userEvent.selectOptions(agency(), "No agency");
    await userEvent.click(saveButton());
    expect(patch).toHaveBeenCalledWith("/api/creators/{creator_id}", {
      params: { path: { creator_id: 3 } },
      body: { entity_id: null },
    });
  });

  it("sends is_roster false for Watchlist", async () => {
    patch.mockImplementation(() => ok({ ...INNA, is_roster: false }));
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Market creator" }));
    await userEvent.click(saveButton());
    expect(patch).toHaveBeenCalledWith("/api/creators/{creator_id}", {
      params: { path: { creator_id: 3 } },
      body: { is_roster: false },
    });
  });

  it("shows a 409 in the dialog and keeps it open", async () => {
    patch.mockRejectedValue(new ApiError(409, { detail: "Delia already exists" }));
    await open();
    await userEvent.clear(nameField());
    await userEvent.type(nameField(), "Delia");
    await userEvent.click(saveButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Delia already exists");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("shows a 422's detail", async () => {
    patch.mockRejectedValue(new ApiError(422, { detail: "Unknown entity: 9" }));
    await open();
    await userEvent.selectOptions(agency(), "Cat Music");
    await userEvent.click(saveButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown entity: 9");
  });

  it("disables Save while the name is empty", async () => {
    await open();
    await userEvent.clear(nameField());
    expect(saveButton()).toBeDisabled();
    await userEvent.type(nameField(), "   ");
    expect(saveButton()).toBeDisabled();
  });
});
