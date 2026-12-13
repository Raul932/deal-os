import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRouter } from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";

const back = vi.fn();
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ back, refresh }) }));

import { CreatorSheet } from "./CreatorSheet";

/** Stands in for a profile control that saves and refreshes the route (pricing, Edit details). */
function SaveButton() {
  const router = useRouter();
  return (
    <button type="button" onClick={() => router.refresh()}>
      Save changes
    </button>
  );
}

function renderSheet() {
  render(
    <CreatorSheet>
      <h1 id="creator-name">Anda Ionescu</h1>
      <SaveButton />
    </CreatorSheet>,
  );
}

describe("CreatorSheet", () => {
  beforeEach(() => {
    back.mockReset();
    refresh.mockReset();
  });

  it("is a dialog named by the profile's heading", async () => {
    renderSheet();
    expect(await screen.findByRole("dialog", { name: "Anda Ionescu" })).toBeInTheDocument();
  });

  it("goes back once when Escape is pressed", async () => {
    renderSheet();
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    expect(back).toHaveBeenCalledTimes(1);
  });

  it("goes back when the close button is clicked", async () => {
    renderSheet();
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    expect(back).toHaveBeenCalledTimes(1);
  });

  it("stays open when the profile saves and refreshes the route", async () => {
    renderSheet();
    await userEvent.click(await screen.findByRole("button", { name: "Save changes" }));
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(back).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Anda Ionescu" })).toBeInTheDocument();
  });
});
