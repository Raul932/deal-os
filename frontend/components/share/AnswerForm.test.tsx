import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import fixture from "../../../contracts/mocks/shared_offer.json";
import { sheetDateTime, type ClientAnswer, type SharedOffer } from "@/lib/share";

const post = vi.fn();
const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  createApi: () => ({ POST: (...args: unknown[]) => post(...args) }),
}));

import { AnswerForm } from "./AnswerForm";

/** Sent, not answered, with Tier 2 extras: Tier 1 €29,500.00, Tier 2 €64,500.00. */
const open = fixture as SharedOffer;
const TOKEN = "tok-123";

const accepted: ClientAnswer = {
  kind: "accepted",
  name: "Maria Enache",
  note: "Please start in January.",
  tier: "tier1",
  total_eur: 29500,
  declined_slot_ids: [],
  at: "2026-12-12T13:20:00Z",
};

const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });
const refused = (status: number, detail: string) => ({
  error: { detail },
  response: new Response(null, { status }),
});

afterEach(() => {
  post.mockReset();
  refresh.mockReset();
});

describe("AnswerForm: the three states", () => {
  it("offers both answers on an open link", () => {
    render(<AnswerForm token={TOKEN} offer={open} />);
    const box = screen.getByRole("region", { name: "Your answer" });
    expect(within(box).getByRole("button", { name: "Ask for changes" })).toBeInTheDocument();
    expect(within(box).getByRole("button", { name: "Accept offer" })).toBeInTheDocument();
    expect(box).toHaveClass("no-print");
  });

  it("shows an accept with its tier and total, and no buttons", () => {
    render(<AnswerForm token={TOKEN} offer={{ ...open, can_answer: false, answer: accepted }} />);
    const box = screen.getByRole("region", { name: "Your answer" });
    expect(box).toHaveTextContent(`Accepted by Maria Enache · ${sheetDateTime(accepted.at)}`);
    expect(box).toHaveTextContent("Creators only · €29,500.00");
    expect(box).toHaveTextContent("“Please start in January.”");
    expect(box).toHaveClass("no-print");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows a change request and says when the client can answer again", () => {
    const changes: ClientAnswer = {
      ...accepted,
      kind: "changes",
      tier: null,
      total_eur: null,
      note: "Swap the Short.",
    };
    render(<AnswerForm token={TOKEN} offer={{ ...open, can_answer: false, answer: changes }} />);
    const box = screen.getByRole("region", { name: "Your answer" });
    expect(box).toHaveTextContent(`You asked for changes · ${sheetDateTime(changes.at)}`);
    expect(box).toHaveTextContent("“Swap the Short.”");
    expect(box).toHaveTextContent("You can answer again once the offer is updated.");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows nothing on a closed link with no answer", () => {
    const { container } = render(<AnswerForm token={TOKEN} offer={{ ...open, can_answer: false, answer: null }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("AnswerForm: sending", () => {
  it("sends an accept with the name, note and tier, then refreshes", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(ok({ ...open, can_answer: false, answer: { ...accepted, tier: "tier2", total_eur: 64500 } }));
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const form = screen.getByRole("region", { name: "Accept this offer" });
    const tiers = within(form).getByRole("group", { name: "What are you accepting?" });
    expect(within(tiers).getByRole("radio", { name: "Creators only · €29,500.00" })).toBeChecked();
    await user.click(within(tiers).getByRole("radio", { name: "Creators and Tier 2 extras · €64,500.00" }));
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "Maria Enache");
    await user.type(within(form).getByRole("textbox", { name: "Note (optional)" }), "Please start in January.");
    await user.click(within(form).getByRole("button", { name: "Accept offer" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(post).toHaveBeenCalledTimes(1);
    const [path, init] = post.mock.calls[0] as [string, { params: unknown; body: unknown }];
    expect(path).toBe("/api/share/{token}/answer");
    expect(init.params).toEqual({ path: { token: TOKEN } });
    expect(init.body).toEqual({
      kind: "accepted",
      name: "Maria Enache",
      note: "Please start in January.",
      tier: "tier2",
      shown_total_cents: 6450000,
    });
    // The answer shows at once, before the refreshed page arrives.
    expect(screen.getByRole("region", { name: "Your answer" })).toHaveTextContent(
      "Creators and Tier 2 extras · €64,500.00",
    );
  });

  it("sends a change request with no tier choice and no tier", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(ok({ ...open, can_answer: false, answer: { ...accepted, kind: "changes", tier: null } }));
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Ask for changes" }));
    const form = screen.getByRole("region", { name: "Ask for changes" });
    expect(within(form).queryByRole("radio")).toBeNull();
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "Maria");
    await user.type(within(form).getByRole("textbox", { name: "Note (optional)" }), "Swap the Short.");
    await user.click(within(form).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    const [, init] = post.mock.calls[0] as [string, { body: unknown }];
    expect(init.body).toEqual({ kind: "changes", name: "Maria", note: "Swap the Short." });
  });

  it("accepts the creators only when the offer has no Tier 2 extras", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(ok({ ...open, can_answer: false, answer: accepted }));
    render(<AnswerForm token={TOKEN} offer={{ ...open, has_tier2: false }} />);
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const form = screen.getByRole("region", { name: "Accept this offer" });
    expect(within(form).queryByRole("radio")).toBeNull();
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "Maria Enache");
    await user.click(within(form).getByRole("button", { name: "Accept offer" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    const [, init] = post.mock.calls[0] as [string, { body: unknown }];
    expect(init.body).toEqual({ kind: "accepted", name: "Maria Enache", note: null, tier: "tier1", shown_total_cents: 2950000 });
  });

  it("needs a name: nothing is sent without one", async () => {
    const user = userEvent.setup();
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const form = screen.getByRole("region", { name: "Accept this offer" });
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "   ");
    await user.click(within(form).getByRole("button", { name: "Accept offer" }));
    expect(post).not.toHaveBeenCalled();
    expect(within(form).getByText("Enter your name")).toBeInTheDocument();
    expect(within(form).getByRole("textbox", { name: "Your name" })).toHaveAttribute("aria-invalid", "true");
  });

  it("says the offer was already answered on a 409, and refreshes", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(refused(409, "This offer was already answered"));
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const form = screen.getByRole("region", { name: "Accept this offer" });
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "Maria Enache");
    await user.click(within(form).getByRole("button", { name: "Accept offer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This offer was already answered");
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("sends the total the page showed, and says to reload when the offer changed (409)", async () => {
    const user = userEvent.setup();
    post.mockResolvedValue(refused(409, "The offer changed since you opened it. Please reload."));
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Accept offer" }));
    const form = screen.getByRole("region", { name: "Accept this offer" });
    await user.type(within(form).getByRole("textbox", { name: "Your name" }), "Maria Enache");
    await user.click(within(form).getByRole("radio", { name: /Creators and Tier 2 extras/ }));
    await user.click(within(form).getByRole("button", { name: "Accept offer" }));
    expect(post.mock.calls[0]?.[1]).toMatchObject({
      body: { kind: "accepted", tier: "tier2", shown_total_cents: 6450000 },
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The offer changed since you opened it. Please reload.");
    expect(within(alert).getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("Cancel goes back to the two buttons", async () => {
    const user = userEvent.setup();
    render(<AnswerForm token={TOKEN} offer={open} />);
    await user.click(screen.getByRole("button", { name: "Ask for changes" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Accept offer" })).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });
});
